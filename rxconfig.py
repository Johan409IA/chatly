import os
import sys

import reflex as rx
from reflex_base import constants as rx_constants
from reflex_base.environment import environment as rx_env
from reflex_base.plugins.sitemap import SitemapPlugin

# Agregar la importación de Radix
from reflex_components_radix.plugin import RadixThemesPlugin

# En dev, Vite/React Router SSR compila con jsxDEV (react/jsx-dev-runtime);
# si el shell padre (p. ej. runners Node/Electron) hereda NODE_ENV=production,
# React carga el runtime de producción sin jsxDEV y el dev server responde 500.
_is_export_or_prod = "export" in sys.argv[1:] or any(
    arg in ("prod", "preview", "--env=prod", "--env=preview") for arg in sys.argv[1:]
)
if (
    not _is_export_or_prod
    and rx_env.REFLEX_ENV_MODE.get() == rx_constants.Env.DEV
    and os.environ.get("NODE_ENV", "").strip().lower() == "production"
):
    os.environ["NODE_ENV"] = "development"

config = rx.Config(
    app_name="Chatly",
    plugins=[SitemapPlugin(), RadixThemesPlugin()],
    frontend_packages=["@supabase/supabase-js"],
    show_built_with_reflex=False,
)
