using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

public sealed class DesktopWindow : Form
{
    private readonly string root, data, profile, identity;
    private readonly int requestedPort;
    private WebView2 view = new WebView2();
    private readonly Label status = new Label();
    private readonly Button retry = new Button();
    private readonly Button browser = new Button();
    private readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
    private readonly EventWaitHandle show, close;
    private Process server;
    private Uri origin;
    private bool closing, checkingClose, approvedClose;
    private bool softwareRendering;
    private int opening;
    private DateTime deadline;
    private int ticks;
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    private static readonly Color Paper = Color.FromArgb(247, 246, 242);

    public static int Run(string root, string data, string cache, string identity, int port, EventWaitHandle show, EventWaitHandle close)
    {
        CoreWebView2Environment.SetLoaderDllFolderPath(Path.Combine(root, "desktop"));
        string profile = Path.Combine(cache, "webview", identity.Substring(0, 24));
        using (var form = new DesktopWindow(root, data, profile, identity, port, show, close))
            Application.Run(form);
        return 0;
    }

    private DesktopWindow(string root, string data, string profile, string identity, int port, EventWaitHandle show, EventWaitHandle close)
    {
        this.root = root; this.data = data; this.profile = profile;
        this.identity = identity; requestedPort = port;
        this.show = show; this.close = close;
        Text = "FormaLex";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        BackColor = Paper;
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.Dpi;
        MinimumSize = new Size(785, 510);
        var area = Screen.PrimaryScreen.WorkingArea;
        Size = new Size(Math.Min(1420, (int)(area.Width * .9)), Math.Min(940, (int)(area.Height * .9)));
        status.Text = "正在打开 FormaLex…";
        status.ForeColor = Color.FromArgb(79, 84, 77);
        status.Font = new Font("Microsoft YaHei UI", 12);
        status.BackColor = Paper;
        status.TextAlign = ContentAlignment.MiddleCenter;
        status.Dock = DockStyle.Fill;
        view.Dock = DockStyle.Fill;
        view.DefaultBackgroundColor = Paper;
        Controls.Add(view);
        Controls.Add(status);
        status.BringToFront();
        retry.Text = "重新加载";
        retry.FlatStyle = FlatStyle.Flat;
        retry.Size = new Size(112, 34);
        retry.Visible = false;
        retry.Click += delegate
        {
            retry.Visible = false;
            browser.Visible = false;
            status.Text = "正在重新打开工作台…";
            if (origin != null) softwareRendering = !softwareRendering;
            Controls.Remove(view);
            view.Dispose();
            view = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = Paper };
            Controls.Add(view);
            status.BringToFront();
            OpenWorkspace(this, EventArgs.Empty);
        };
        Controls.Add(retry);
        browser.Text = "在系统浏览器继续";
        browser.FlatStyle = FlatStyle.Flat;
        browser.Size = new Size(145, 34);
        browser.Visible = false;
        browser.Click += delegate
        {
            if (origin == null) return;
            try { Process.Start(new ProcessStartInfo(origin.AbsoluteUri) { UseShellExecute = true }); }
            catch (Exception) { Report("请在浏览器打开 " + origin.AbsoluteUri + "。"); }
        };
        Controls.Add(browser);
        SizeChanged += delegate { if (retry.Visible) PlaceRecoveryButtons(); };
        Shown += OpenWorkspace;
        timer.Interval = 350;
        timer.Tick += Tick;
        timer.Start();
    }

    private async void OpenWorkspace(object sender, EventArgs args)
    {
        int attempt = ++opening;
        deadline = DateTime.UtcNow.AddSeconds(22);
        try
        {
            Directory.CreateDirectory(profile);
            int priorPort = requestedPort == 0 ? 8765 : requestedPort;
            // The legacy controller may still own this project's in-memory state.
            if (origin == null && LegacyMatches(priorPort))
            {
                Report("此工作区正在旧版 FormaLex 中打开。请保存并关闭旧版工作台，再点击「重新加载」。");
                return;
            }
            if (origin == null)
            {
                int preferred = requestedPort == 0 ? 21000 + Convert.ToInt32(identity.Substring(0, 4), 16) % 22000 : requestedPort;
                try { origin = await StartServer(preferred); }
                catch (IOException)
                {
                    if (requestedPort != 0 || closing) throw;
                }
                if (origin == null) origin = await StartServer(0);
            }
            if (closing) return;
            var options = softwareRendering ? new CoreWebView2EnvironmentOptions("--disable-gpu --in-process-gpu") : null;
            var environment = await CoreWebView2Environment.CreateAsync(null, softwareRendering ? profile + "-software" : profile, options);
            if (closing || attempt != opening) return;
            await view.EnsureCoreWebView2Async(environment);
            if (closing || attempt != opening) return;
            var core = view.CoreWebView2;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = true;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsZoomControlEnabled = true;
            core.Settings.IsBuiltInErrorPageEnabled = false;
            core.NewWindowRequested += delegate(object _, CoreWebView2NewWindowRequestedEventArgs e)
            {
                e.Handled = true;
                Uri url;
                if (e.IsUserInitiated && Uri.TryCreate(e.Uri, UriKind.Absolute, out url) &&
                    (url.Scheme == "https" || url.Scheme == "http"))
                    Process.Start(new ProcessStartInfo(url.AbsoluteUri) { UseShellExecute = true });
            };
            core.NavigationStarting += delegate(object _, CoreWebView2NavigationStartingEventArgs e)
            {
                Uri destination;
                if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out destination) ||
                    !String.Equals(destination.GetLeftPart(UriPartial.Authority), origin.GetLeftPart(UriPartial.Authority), StringComparison.Ordinal))
                    e.Cancel = true;
            };
            // Serve this executable's static resources to the desktop view.
            core.AddWebResourceRequestedFilter(origin.AbsoluteUri + "*", CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += ServeAsset;
            core.ProcessFailed += delegate(object _, CoreWebView2ProcessFailedEventArgs e)
            {
                if (attempt != opening || closing) return;
                if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited ||
                    e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited)
                    Report("系统 WebView2 渲染进程已退出。可重新加载，切换图形渲染模式。");
            };
            core.NavigationCompleted += delegate(object _, CoreWebView2NavigationCompletedEventArgs e)
            {
                if (attempt != opening || closing) return;
                deadline = DateTime.MaxValue;
                if (e.IsSuccess) { retry.Visible = false; browser.Visible = false; status.Visible = false; view.Focus(); }
                else if (!closing) Report("工作台加载失败（" + e.WebErrorStatus + "），请关闭窗口后重新打开。");
            };
            core.Navigate(origin.AbsoluteUri);
        }
        catch (Exception e)
        {
            if (!closing && attempt == opening) Report("无法打开工作台。\r\n" + e.GetBaseException().Message +
                "\r\n\r\n请确认本机已安装 Microsoft Edge WebView2 Runtime。");
        }
    }

    private static Uri Address(int port) { return new Uri("http://127.0.0.1:" + port + "/"); }

    private static Dictionary<string, object> GetJson(int port, string route)
    {
        var req = (HttpWebRequest)WebRequest.Create(new Uri(Address(port), route));
        req.Proxy = null; req.Timeout = 550; req.ReadWriteTimeout = 550; req.AllowAutoRedirect = false;
        using (var res = (HttpWebResponse)req.GetResponse())
        {
            if (res.StatusCode != HttpStatusCode.OK || res.Headers["Server"] == null ||
                !res.Headers["Server"].StartsWith("FormaLex/", StringComparison.Ordinal) ||
                res.ContentLength < 1 || res.ContentLength > 250000) return null;
            using (var reader = new StreamReader(res.GetResponseStream(), Encoding.UTF8))
                return Json.Deserialize<Dictionary<string, object>>(reader.ReadToEnd());
        }
    }

    private bool LegacyMatches(int port)
    {
        string profileFile = Path.Combine(data, "profiles.json");
        if (!File.Exists(profileFile)) return false;
        try
        {
            // A legacy host's named mutex proves that the old desktop controller is running.
            using (var legacy = Mutex.OpenExisting(@"Local\FormaLex.Host." + port))
            {
                var health = GetJson(port, "api/health");
                Version release;
                if (health == null || !Equals(health["app"], "FormaLex") ||
                    !Version.TryParse(Convert.ToString(health["version"]), out release)) return false;
                var local = Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(profileFile));
                var live = GetJson(port, "api/settings");
                if (live == null || !Equals(live["activeId"], local["activeId"])) return false;
                var ids = new HashSet<string>(((IDictionary<string, object>)local["accounts"]).Keys);
                var seen = new HashSet<string>();
                foreach (var record in (IEnumerable)live["accounts"])
                    seen.Add((string)((IDictionary<string, object>)record)["id"]);
                return ids.Count > 0 && ids.SetEquals(seen);
            }
        }
        catch (WaitHandleCannotBeOpenedException) { return false; }
        catch (WebException) { return false; }
        catch (IOException) { return false; }
        catch (ArgumentException) { return false; }
        catch (KeyNotFoundException) { return false; }
        catch (InvalidCastException) { return false; }
    }

    private static string Quote(string value)
    {
        if (value.IndexOf('"') >= 0) throw new ArgumentException("目录名无效。");
        int trailing = value.Length - value.TrimEnd('\\').Length;
        return "\"" + value + new string('\\', trailing) + "\"";
    }

    private async Task<Uri> StartServer(int port)
    {
        var start = new ProcessStartInfo(Path.Combine(root, "runtime", "python.exe"),
            "-X utf8 -B -E -s server.py --control-stdin --port " + port + " --data-dir " + Quote(data));
        start.WorkingDirectory = root;
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.RedirectStandardInput = true;
        start.RedirectStandardOutput = true;
        start.RedirectStandardError = true;
        start.StandardOutputEncoding = Encoding.UTF8;
        start.StandardErrorEncoding = Encoding.UTF8;
        var child = new Process { StartInfo = start };
        string detail = "";
        child.ErrorDataReceived += delegate(object _, DataReceivedEventArgs e) { if (e.Data != null) detail = e.Data; };
        try
        {
            child.Start();
            server = child;
            child.BeginErrorReadLine();
            var first = child.StandardOutput.ReadLineAsync();
            if (await Task.WhenAny(first, Task.Delay(18000)) != first)
                throw new IOException("本地服务启动超时。");
            string line = await first;
            Uri url;
            if (line == null || !line.StartsWith("FormaLex ", StringComparison.Ordinal) ||
                !Uri.TryCreate(line.Substring(9), UriKind.Absolute, out url) ||
                url.Host != "127.0.0.1" || url.Scheme != "http" || url.AbsolutePath != "/")
                throw new IOException("本地服务未能启动。" + detail);
            return url;
        }
        catch { if (ReferenceEquals(server, child)) StopServer(); throw; }
    }

    private void ServeAsset(object sender, CoreWebView2WebResourceRequestedEventArgs e)
    {
        if (e.Request.Method != "GET") return;
        var uri = new Uri(e.Request.Uri);
        string key = Uri.UnescapeDataString(uri.AbsolutePath.TrimStart('/'));
        if (key.Length == 0) key = "index.html";
        if (key.Contains("/") || key.Contains("\\") || key.Contains(":") || key.StartsWith(".")) return;
        string path = Path.Combine(root, "web", key);
        if (!File.Exists(path)) return;
        string mime;
        switch (Path.GetExtension(key).ToLowerInvariant())
        {
            case ".html": mime = "text/html; charset=utf-8"; break;
            case ".js": mime = "text/javascript; charset=utf-8"; break;
            case ".css": mime = "text/css; charset=utf-8"; break;
            case ".svg": mime = "image/svg+xml"; break;
            case ".png": mime = "image/png"; break;
            case ".woff2": mime = "font/woff2"; break;
            case ".webp": mime = "image/webp"; break;
            default: return;
        }
        e.Response = view.CoreWebView2.Environment.CreateWebResourceResponse(
            new MemoryStream(File.ReadAllBytes(path), false), 200, "OK",
            "Content-Type: " + mime + "\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff");
    }

    private void Tick(object sender, EventArgs e)
    {
        if (close.WaitOne(0)) { Close(); return; }
        if (opening > 0 && DateTime.UtcNow > deadline && status.Visible && !retry.Visible)
            Report("系统 WebView2 尚未完成页面加载。可重新加载，切换图形渲染模式。");
        if (show.WaitOne(0))
        {
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Show(); Activate(); BringToFront();
        }
        if (origin != null && !closing && ++ticks % 12 == 0 && server != null && server.HasExited)
            Report("本地服务已退出，请重新打开工作台。");
    }

    private void Report(string message)
    {
        status.Text = message; status.Visible = true; status.BringToFront();
        browser.Visible = origin != null;
        PlaceRecoveryButtons();
        retry.Visible = true; retry.BringToFront();
        if (browser.Visible) browser.BringToFront();
    }

    private void PlaceRecoveryButtons()
    {
        int total = retry.Width + (browser.Visible ? browser.Width + 10 : 0);
        retry.Location = new Point(Math.Max(12, (ClientSize.Width - total) / 2), ClientSize.Height / 2 + 72);
        browser.Location = new Point(retry.Right + 10, retry.Top);
    }

    private void StopServer()
    {
        var child = server;
        server = null;
        if (child == null) return;
        try
        {
            if (!child.HasExited)
            {
                child.StandardInput.WriteLine("stop");
                child.StandardInput.Close();
                if (!child.WaitForExit(4500)) { child.Kill(); child.WaitForExit(2000); }
            }
        }
        catch (InvalidOperationException) { } catch (IOException) { }
        finally { child.Dispose(); }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        base.OnFormClosing(e);
        if (e.Cancel || approvedClose || retry.Visible || view.CoreWebView2 == null ||
            e.CloseReason == CloseReason.WindowsShutDown || e.CloseReason == CloseReason.TaskManagerClosing) return;
        e.Cancel = true;
        if (checkingClose) return;
        checkingClose = true;
        ConfirmClose();
    }

    private async void ConfirmClose()
    {
        try
        {
            var inspection = view.CoreWebView2.ExecuteScriptAsync(
                "Boolean(window.formalexHasUnsavedChanges && window.formalexHasUnsavedChanges())");
            bool unconfirmed = await Task.WhenAny(inspection, Task.Delay(1600)) != inspection;
            bool dirty = !unconfirmed && await inspection == "true";
            if ((dirty || unconfirmed) && MessageBox.Show(this,
                dirty ? "文稿或修改意见尚未保存。仍要关闭 FormaLex 吗？" : "页面尚未响应，无法确认修改是否已保存。仍要关闭吗？",
                "关闭 FormaLex", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        }
        catch (InvalidOperationException) { }
        catch (System.Runtime.InteropServices.COMException) { }
        finally { checkingClose = false; }
        approvedClose = true;
        BeginInvoke(new Action(Close));
    }

    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        closing = true;
        timer.Stop();
        timer.Dispose();
        view.Dispose();
        StopServer();
        base.OnFormClosed(e);
    }
}
