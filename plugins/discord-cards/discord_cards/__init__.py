"""Hermes plugin entry point: wire card rendering into the Discord adapter."""


def register(ctx):
    def _wire(bot, adapter):
        # Imported here so register() works even if the Discord SDK is absent.
        from .wiring import install

        install(adapter)

    ctx.register_platform_handler("discord", _wire)
