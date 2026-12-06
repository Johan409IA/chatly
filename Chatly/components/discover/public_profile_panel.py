"""Panel modal del perfil público visto desde el encabezado del chat (§5.5)."""

import reflex as rx

from Chatly.state.public_profile_state import PublicProfileState


def _interest_chip(interest) -> rx.Component:
    return rx.box(
        rx.text(
            interest.name + " · " + interest.category,
            class_name="chatly-profile__tag-text",
        ),
        class_name="chatly-profile__tag",
    )


def _panel_body() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.text("Perfil", class_name="chatly-discover__detail-title"),
            rx.button(
                rx.icon("x", size=14),
                on_click=PublicProfileState.close_panel,
                variant="ghost",
                type="button",
                aria_label="Cerrar perfil",
                class_name="chatly-discover__close",
            ),
            align="center",
            justify="between",
            width="100%",
        ),
        rx.cond(
            PublicProfileState.is_loading,
            rx.center(rx.spinner(size="3"), padding="2rem"),
            rx.vstack(
                # Avatar público (Iteración 11): el estado ya lo cargaba pero
                # no se pintaba; sin foto, iniciales.
                rx.box(
                    rx.cond(
                        PublicProfileState.profile_avatar_url != "",
                        rx.image(
                            src=PublicProfileState.profile_avatar_url,
                            alt="",
                            width="72px",
                            height="72px",
                            object_fit="cover",
                            border_radius="50%",
                        ),
                        rx.text(
                            PublicProfileState.profile_initials,
                            class_name="chatly-profile__avatar-fallback",
                        ),
                    ),
                    class_name="chatly-discover__avatar chatly-discover__avatar--profile",
                ),
                rx.text(PublicProfileState.profile_name, class_name="chatly-discover__name"),
                rx.text(
                    "@" + PublicProfileState.profile_alias,
                    class_name="chatly-discover__count",
                ),
                rx.cond(
                    (PublicProfileState.profile_age > 0)
                    | (PublicProfileState.profile_gender != ""),
                    rx.text(
                        rx.cond(
                            PublicProfileState.profile_age > 0,
                            PublicProfileState.profile_age.to_string() + " años",
                            "",
                        )
                        + rx.cond(
                            (PublicProfileState.profile_age > 0)
                            & (PublicProfileState.profile_gender != ""),
                            " · ",
                            "",
                        )
                        + PublicProfileState.profile_gender,
                        class_name="chatly-discover__count",
                    ),
                    rx.fragment(),
                ),
                rx.cond(
                    PublicProfileState.has_interests,
                    rx.vstack(
                        rx.text("Intereses", class_name="chatly-chat__info-section-title"),
                        rx.hstack(
                            rx.foreach(PublicProfileState.profile_interests, _interest_chip),
                            wrap="wrap",
                            spacing="2",
                        ),
                        align="start",
                        spacing="2",
                        width="100%",
                    ),
                    rx.cond(
                        PublicProfileState.profile_is_public,
                        rx.text(
                            "Sin intereses configurados todavía.",
                            class_name="chatly-discover__count",
                        ),
                        rx.text(
                            "Esta persona mantiene su perfil privado: sus "
                            "intereses no son visibles.",
                            class_name="chatly-discover__count",
                        ),
                    ),
                ),
                align="start",
                spacing="2",
                width="100%",
            ),
        ),
        rx.cond(
            PublicProfileState.profile_error != "",
            rx.text(PublicProfileState.profile_error, class_name="chatly-discover__badge-full"),
            rx.fragment(),
        ),
        align="start",
        spacing="3",
        width="100%",
    )


def public_profile_panel() -> rx.Component:
    """Diálogo de perfil público; se superpone al chat cuando está abierto."""
    return rx.cond(
        PublicProfileState.panel_open,
        rx.box(
            rx.box(
                _panel_body(),
                class_name="chatly-discover__detail",
            ),
            class_name="chatly-discover__modal",
            on_click=PublicProfileState.close_panel,
        ),
        rx.fragment(),
    )
