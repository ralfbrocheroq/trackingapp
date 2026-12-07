import os
import socket
import uvicorn


def lan_ip() -> str:
    """Best guess at this computer's address on the local network."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no traffic is actually sent
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    port = int(os.environ.get("WATCHTOWER_PORT", "4000"))
    print("=" * 60)
    print(" Watchtower server")
    print(f" Other computers connect to:  http://{lan_ip()}:{port}")
    print(f" This computer:               http://127.0.0.1:{port}")
    print("=" * 60)
    uvicorn.run("app.main:app", host="0.0.0.0", port=port)