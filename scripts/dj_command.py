"""One command from AutoHotkey; no local fallback when the tunnel fails."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from desktop_client import send_command


if __name__ == '__main__':
    try:
        send_command(sys.argv[1])
    except Exception as error:
        message = ('DJ command could not be confirmed. Check the NUC and SSH tunnel. '
                   'It was not retried automatically. (' + type(error).__name__ + ')')
        if sys.platform == 'win32':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, 'Spotify DJ', 0x30)
        else:
            print(message, file=sys.stderr)
        sys.exit(1)
