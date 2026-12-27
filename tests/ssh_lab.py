"""Disposable loopback SSH endpoint for the integration test. Requires asyncssh."""

import asyncio
import json
import os
import shlex
import sys
from pathlib import Path

import asyncssh


async def main(folder, launcher):
    host, user = (asyncssh.generate_private_key("ssh-ed25519") for _ in range(2))
    folder.mkdir(mode=0o700)
    identity = folder / "identity"
    user.write_private_key(identity)
    identity.chmod(0o600)
    allowed = set()
    clients = set()
    home = folder.parent / "peer"

    class Server(asyncssh.SSHServer):
        def connection_made(self, conn):
            self.conn = conn
            clients.add(conn)

        def connection_lost(self, exc):
            clients.discard(self.conn)

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return username == "lab" and key == user.convert_to_public()

        def connection_requested(self, dest_host, dest_port, orig_host, orig_port):
            return dest_host == "127.0.0.1" and dest_port in allowed

    async def handle(proc):
        args = shlex.split(proc.command or "")
        if len(args) != 7 or args[:-1] != [
            "env",
            "ROBOTOPS_HOME=" + str(home),
            str(launcher),
            "machine",
            "serve",
            "--json",
        ]:
            proc.exit(1)
            return
        port = json.loads(args[-1])["port"]
        if type(port) is not int or not 20000 <= port < 60000:
            proc.exit(1)
            return
        env = dict(
            os.environ,
            ROBOTOPS_HOME=str(home),
            ROBOTOPS_ARTIFACTS=str(home / "artifacts"),
            ROBOTOPS_REPORTS=str(home / "reports"),
        )
        child = await asyncio.create_subprocess_exec(
            *args[2:],
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        try:
            child.stdin.write(await proc.stdin.readline())
            await child.stdin.drain()
            hello = await child.stdout.readline()
            allowed.add(port)
            proc.stdout.write(hello)
            await proc.stdin.read(1)
        finally:
            allowed.discard(port)
            child.stdin.close()
            await child.wait()
            proc.exit(0)

    listener = await asyncssh.create_server(
        Server,
        "127.0.0.1",
        0,
        server_host_keys=[host],
        process_factory=handle,
        encoding=None,
    )
    port = listener.get_port()
    known = folder / "known_hosts"
    known.write_text(f"[127.0.0.1]:{port} {host.export_public_key().decode()}")
    (folder / "ssh_config").write_text(f"""Host gpu-test
    HostName 127.0.0.1
    Port {port}
    User lab
    IdentitiesOnly yes
    IdentityFile "{identity}"
    UserKnownHostsFile "{known}"
    GlobalKnownHostsFile /dev/null
""")
    print("ready", flush=True)
    while not (folder / "stop").exists():
        if (folder / "drop").exists():
            for client in list(clients):
                client.abort()
            (folder / "drop").unlink()
        await asyncio.sleep(0.05)
    listener.close()
    await listener.wait_closed()


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
