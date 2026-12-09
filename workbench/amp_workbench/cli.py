import argparse
import json

from .settings import Settings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["api", "worker", "init", "import"])
    parser.add_argument("--path")
    parser.add_argument("--name", default="Imported AMP evaluation")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.command == "api":
        import uvicorn
        uvicorn.run("amp_workbench.api:create_app", factory=True, host="127.0.0.1", port=args.port)
    elif args.command == "worker":
        from .worker import worker_main
        worker_main()
    else:
        from .db import Store
        settings = Settings()
        store = Store(settings.database_url)
        store.initialize()
        if args.command == "import":
            from .schemas import ImportInput
            from .service import import_run
            result = import_run(settings, store, ImportInput(relative_path=args.path, name=args.name))
            print(json.dumps({k: result[k] for k in ("id", "name", "status")}))
        store.engine.dispose()


if __name__ == "__main__":
    main()
