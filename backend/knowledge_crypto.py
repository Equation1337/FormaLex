"""Small AES-GCM adapter over maintained cryptography providers."""

import ctypes as C
from functools import lru_cache
from pathlib import Path
import sys


_KEY = 32
_NONCE = 12
_TAG = 16
_EVP_GET_TAG = 0x10
_EVP_SET_TAG = 0x11
_CC_AES = 0


class InvalidTag(ValueError):
    """The supplied ciphertext or its associated data could not be authenticated."""


def _function(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


def _assert_ok(status):
    if status != 1:
        raise RuntimeError("系统加密组件无法完成资料库操作。")


class _OpenSSL:
    """AES-GCM via the OpenSSL EVP interface shared by 1.1.1 and 3.x."""

    def __init__(self, library):
        pointer, size = C.c_void_p, C.c_int
        self.new = _function(library, "EVP_CIPHER_CTX_new", pointer)
        self.free = _function(library, "EVP_CIPHER_CTX_free", None, pointer)
        self.aes = _function(library, "EVP_aes_256_gcm", pointer)
        self.init = _function(library, "EVP_CipherInit_ex", size, pointer, pointer, pointer, pointer, pointer, size)
        self.update = _function(library, "EVP_CipherUpdate", size, pointer, pointer, C.POINTER(size), pointer, size)
        self.finish = _function(library, "EVP_CipherFinal_ex", size, pointer, pointer, C.POINTER(size))
        self.control = _function(library, "EVP_CIPHER_CTX_ctrl", size, pointer, size, size, pointer)

    def process(self, key, nonce, data, aad, tag):
        encrypt = tag is None
        tag_buffer = C.create_string_buffer(_TAG) if encrypt else C.create_string_buffer(tag, _TAG)
        output = C.create_string_buffer(len(data) + _TAG)
        written = C.c_int()
        final = C.c_int()
        context = self.new()
        if not context:
            raise RuntimeError("系统加密组件无法建立资料库加密会话。")
        try:
            # EVP AES-GCM defaults to the 12-byte nonce required by this format.
            _assert_ok(self.init(context, self.aes(), None, key, nonce, int(encrypt)))
            if aad:
                _assert_ok(self.update(context, None, C.byref(written), aad, len(aad)))
            _assert_ok(self.update(context, output, C.byref(written), data, len(data)))
            if not 0 <= written.value <= len(data):
                raise RuntimeError("系统加密组件返回了无效输出。")
            if not encrypt:
                _assert_ok(self.control(context, _EVP_SET_TAG, _TAG, tag_buffer))
            status = self.finish(context, C.byref(output, written.value), C.byref(final))
            if not encrypt and status != 1:
                raise InvalidTag
            _assert_ok(status)
            if written.value + final.value != len(data):
                raise RuntimeError("系统加密组件返回了无效输出。")
            result = output[:len(data)]
            if encrypt:
                _assert_ok(self.control(context, _EVP_GET_TAG, _TAG, tag_buffer))
                result += tag_buffer.raw
            return result
        finally:
            self.free(context)
            C.memset(output, 0, len(output))


class _CommonCrypto:
    """Use the macOS one-shot AES-GCM functions, including tag verification."""

    def __init__(self, library):
        pointer, size = C.c_void_p, C.c_size_t
        arguments = (C.c_uint32, pointer, size, pointer, size, pointer,
                     size, pointer, size, pointer, pointer, size)
        self.encrypt = _function(library, "CCCryptorGCMOneshotEncrypt", C.c_int32, *arguments)
        self.decrypt = _function(library, "CCCryptorGCMOneshotDecrypt", C.c_int32, *arguments)

    def process(self, key, nonce, data, aad, tag):
        encrypt = tag is None
        operation = self.encrypt if encrypt else self.decrypt
        tag_buffer = C.create_string_buffer(_TAG) if encrypt else C.create_string_buffer(tag, _TAG)
        output = C.create_string_buffer(max(len(data), 1))
        try:
            status = operation(_CC_AES, key, len(key), nonce, len(nonce), aad, len(aad),
                               data, len(data), output, tag_buffer, _TAG)
            if status != 0:
                if not encrypt:
                    raise InvalidTag
                raise RuntimeError("系统加密组件无法完成资料库操作。")
            result = output[:len(data)]
            return result + tag_buffer.raw if encrypt else result
        finally:
            C.memset(output, 0, len(output))


class _PyCryptodome:
    def __init__(self, aes):
        self.aes = aes

    def process(self, key, nonce, data, aad, tag):
        cipher = self.aes.new(key, self.aes.MODE_GCM, nonce=nonce, mac_len=_TAG)
        cipher.update(aad)
        if tag is None:
            result, tag = cipher.encrypt_and_digest(data)
            return result + tag
        try:
            return cipher.decrypt_and_verify(data, tag)
        except ValueError:
            raise InvalidTag from None


@lru_cache(maxsize=1)
def _provider():
    try:
        from Cryptodome.Cipher import AES
    except ImportError:
        pass
    else:
        return _PyCryptodome(AES)

    if sys.platform == "darwin":
        adapter = _CommonCrypto
        names = ("/usr/lib/system/libcommonCrypto.dylib", "/usr/lib/libSystem.B.dylib")
    elif sys.platform == "win32":
        adapter = _OpenSSL
        base = Path(sys.base_prefix)
        names = tuple(str(base / folder / name) for folder in ("DLLs", "bin", "")
                      for name in ("libcrypto-3-x64.dll", "libcrypto-3-arm64.dll", "libcrypto-3.dll"))
    elif sys.platform.startswith("linux"):
        adapter = _OpenSSL
        names = ("libcrypto.so.3", "libcrypto.so.1.1")
    else:
        names = ()
    for name in names:
        try:
            return adapter(C.CDLL(name))
        except (OSError, AttributeError):
            continue
    raise RuntimeError("没有可用的 AES-GCM 加密组件。请使用完整版 FormaLex，或安装系统 OpenSSL。")


class AESGCM:
    """12-byte nonces, 32-byte keys and a 16-byte tag appended to ciphertext."""

    def __init__(self, key):
        if not isinstance(key, bytes) or len(key) != _KEY:
            raise ValueError("需要 256 位 AES 密钥。")
        self._key = key
        self._provider = _provider()

    def encrypt(self, nonce, plaintext, associated):
        if not isinstance(nonce, bytes) or len(nonce) != _NONCE:
            raise ValueError("AES-GCM 随机值长度错误。")
        return self._provider.process(self._key, nonce, plaintext, associated, None)

    def decrypt(self, nonce, ciphertext, associated):
        if not isinstance(nonce, bytes) or len(nonce) != _NONCE or len(ciphertext) < _TAG:
            raise InvalidTag
        return self._provider.process(self._key, nonce, ciphertext[:-_TAG], associated, ciphertext[-_TAG:])

