import socket

HOST = "127.0.0.1"
PORT = 8765


def send(state: str) -> None:
    """Send a face state string over UDP to 127.0.0.1:8765, ignoring any errors."""
    try:
        data = str(state).strip().encode("utf-8")[:32]
        if not data:
            return
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(data, (HOST, PORT))
    except Exception:
        pass
