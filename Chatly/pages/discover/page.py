"""Página Descubrir: personas y grupos por intereses compartidos (Iteración 8)."""

import reflex as rx

from Chatly.components.discover.discover_view import discover_page


def discover_page_route() -> rx.Component:
    """Contenido protegido de la ruta /discover."""
    return discover_page()
