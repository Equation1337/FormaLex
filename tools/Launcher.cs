using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("FormaLex")]
[assembly: AssemblyProduct("FormaLex")]

internal static class Launcher
{
    private static readonly Assembly Self = Assembly.GetExecutingAssembly();
    private static readonly StringComparer Names = StringComparer.OrdinalIgnoreCase;

    [STAThread]
    private static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            string data = ExistingWorkspace();
            string cache = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "FormaLex", "desktop");
            bool stop = false;
            int port = 0;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--data-dir" && i + 1 < args.Length) data = Path.GetFullPath(args[++i]);
                else if (args[i] == "--cache-dir" && i + 1 < args.Length) cache = Path.GetFullPath(args[++i]);
                else if (args[i] == "--port" && i + 1 < args.Length) port = int.Parse(args[++i]);
                else if (args[i] == "--stop") stop = true;
                else throw new ArgumentException("无法识别启动参数。");
            }
            if (port < 0 || port > 65535) throw new ArgumentException("端口超出范围。");
            string identity = HashText(Path.GetFullPath(data).TrimEnd('\\').ToUpperInvariant());
            string prefix = @"Local\FormaLex.Desktop." + identity;
            if (stop) return Signal(prefix + ".Close") ? 0 : 1;
            bool owner;
            using (var guard = new Mutex(true, prefix, out owner))
            {
                string version = Self.GetName().Version.ToString(3);
                string versionMarker = prefix + ".Release." + version;
                if (!owner)
                {
                    for (int i = 0; i < 60; i++)
                    {
                        if (EventExists(versionMarker))
                        {
                            if (Signal(prefix + ".Show")) return 0;
                        }
                        else if (EventExists(prefix + ".Show"))
                        {
                            MessageBox.Show("此工作区正在使用另一个版本的 FormaLex。\r\n请保存并关闭原窗口，再打开此文件以使用 " +
                                version + "。", "FormaLex · 工作区已打开", MessageBoxButtons.OK, MessageBoxIcon.Information);
                            return 0;
                        }
                        Thread.Sleep(50);
                    }
                    throw new IOException("正在打开同一个工作区，请稍候。");
                }
                // Publish the release before the legacy activation event becomes visible.
                using (var marker = new EventWaitHandle(false, EventResetMode.ManualReset, versionMarker))
                using (var show = new EventWaitHandle(false, EventResetMode.AutoReset, prefix + ".Show"))
                using (var close = new EventWaitHandle(false, EventResetMode.AutoReset, prefix + ".Close"))
                {
                    string root = Materialize(cache);
                    var host = Assembly.LoadFrom(Path.Combine(root, "desktop", "FormaLex.Desktop.dll"));
                    var run = host.GetType("DesktopWindow", true).GetMethod("Run", BindingFlags.Static | BindingFlags.Public);
                    return (int)run.Invoke(null, new object[] { root, data, cache, identity, port, show, close });
                }
            }
        }
        catch (Exception error)
        {
            var detail = error.GetBaseException();
            MessageBox.Show(detail.Message, "FormaLex · 启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static string ExistingWorkspace()
    {
        string preferred = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "FormaLex", "workspace");
        string beside = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        var candidates = new List<string>();
        if (String.Equals(Path.GetFileName(beside), "dist", StringComparison.OrdinalIgnoreCase))
            candidates.Add(Path.Combine(Path.GetDirectoryName(beside), "workspace-data"));
        string parent = Path.GetDirectoryName(beside);
        if (String.Equals(Path.GetFileName(parent), "dist", StringComparison.OrdinalIgnoreCase))
            candidates.Add(Path.Combine(Path.GetDirectoryName(parent), "workspace-data"));
        candidates.Add(Path.Combine(beside, "workspace-data"));
        candidates.Add(preferred);
        candidates.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads", "FormaLex", "workspace-data"));
        foreach (string path in candidates)
            if (File.Exists(Path.Combine(path, "profiles.json"))) return path;
        return preferred;
    }

    private static bool Signal(string name)
    {
        try { using (var signal = EventWaitHandle.OpenExisting(name)) return signal.Set(); }
        catch (WaitHandleCannotBeOpenedException) { return false; }
    }

    private static bool EventExists(string name)
    {
        try { using (EventWaitHandle.OpenExisting(name)) return true; }
        catch (WaitHandleCannotBeOpenedException) { return false; }
    }

    private static string Digest(Stream input)
    {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
    }

    private static string HashText(string value)
    {
        using (var input = new MemoryStream(Encoding.UTF8.GetBytes(value))) return Digest(input);
    }

    private static string SafeRelativePath(string key)
    {
        if (String.IsNullOrEmpty(key) || key.IndexOfAny(new[] { '\\', ':', '\0' }) >= 0 || Path.IsPathRooted(key))
            throw new InvalidDataException("资源路径无效。");
        foreach (string part in key.Split('/'))
            if (part.Length == 0 || part == "." || part == ".." || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
                throw new InvalidDataException("资源路径无效。");
        return key.Replace('/', Path.DirectorySeparatorChar);
    }

    private static bool Matches(string directory, Dictionary<string, string> files)
    {
        if (!Directory.Exists(directory)) return false;
        try
        {
            var pending = new Stack<string>();
            pending.Push(directory);
            int count = 0;
            while (pending.Count > 0)
            {
                var dir = pending.Pop();
                if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0) return false;
                foreach (var path in Directory.EnumerateFileSystemEntries(dir))
                {
                    var attr = File.GetAttributes(path);
                    if ((attr & FileAttributes.ReparsePoint) != 0) return false;
                    if ((attr & FileAttributes.Directory) != 0) { pending.Push(path); continue; }
                    string expect;
                    if (!files.TryGetValue(path.Substring(directory.Length + 1), out expect)) return false;
                    using (var file = File.OpenRead(path))
                        if (Digest(file) != expect) return false;
                    count++;
                }
            }
            return count == files.Count;
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    private static string Materialize(string cache)
    {
        string manifest;
        using (var stream = Self.GetManifestResourceStream("FormaLex.Manifest"))
        using (var reader = new StreamReader(stream, Encoding.UTF8)) manifest = reader.ReadToEnd();
        var files = new Dictionary<string, string>(Names);
        foreach (string line in manifest.Split(new[] {'\n'}, StringSplitOptions.RemoveEmptyEntries))
        {
            var pieces = line.TrimEnd('\r').Split('\t');
            if (pieces.Length != 2 || pieces[0].Length != 64) throw new InvalidDataException("应用资源清单无效。");
            files.Add(SafeRelativePath(pieces[1]), pieces[0]);
        }
        string release = HashText(manifest);
        string builds = Path.Combine(cache, "builds");
        Directory.CreateDirectory(builds);
        using (var gate = new Mutex(false, @"Local\FormaLex.Extract." + release))
        {
            try { gate.WaitOne(); } catch (AbandonedMutexException) { }
            try
            {
                foreach (var existing in Directory.EnumerateDirectories(builds, release + "*"))
                    if (Matches(existing, files)) return existing;
                string working = Path.Combine(builds, ".staging-" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(working);
                using (var payload = Self.GetManifestResourceStream("FormaLex.Payload"))
                using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
                {
                    foreach (var item in zip.Entries)
                    {
                        string key = SafeRelativePath(item.FullName);
                        if (!files.ContainsKey(key)) throw new InvalidDataException("应用内含未知资源。");
                        string path = Path.Combine(working, key);
                        Directory.CreateDirectory(Path.GetDirectoryName(path));
                        using (var input = item.Open())
                        using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                            input.CopyTo(output);
                    }
                }
                if (!Matches(working, files)) throw new InvalidDataException("应用文件校验失败，请重新获取 FormaLex.exe。");
                string target = Path.Combine(builds, release);
                if (Directory.Exists(target) || File.Exists(target)) target += "-" + Guid.NewGuid().ToString("N");
                Directory.Move(working, target);
                return target;
            }
            finally { gate.ReleaseMutex(); }
        }
    }
}
