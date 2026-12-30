import uvicorn

from saneamento.config import load_web_settings
from saneamento.web import create_app


def main() -> None:
    settings = load_web_settings()
    uvicorn.run(
        create_app(settings),
        host=settings.web_host,
        port=settings.web_port,
    )


if __name__ == "__main__":
    main()
