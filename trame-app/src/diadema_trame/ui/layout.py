"""Layout Vuetify 3: solo presentazione, nessuna logica VTK/Slicer."""
from trame.ui.vuetify3 import SinglePageWithDrawerLayout
from trame.widgets import client, html
from trame.widgets import vuetify3 as v3


def build_ui(server, layout_manager, cb):
    """cb: dict di callback (set_layout, set_opacity, set_visible, set_window_level) fornite dall'app."""
    trig = {k: server.controller.trigger_name(f) for k, f in cb.items()}
    with SinglePageWithDrawerLayout(server) as ui:
        client.Style("html { overflow-y: auto; }")
        ui.title.set_text("DIADEMA - viewer derivati (spike)")
        with ui.toolbar:
            v3.VSpacer()
            with v3.VBtnToggle(
                v_model=("layout_id", "MPR"), mandatory=True, density="compact",
                update_modelValue=f"trigger('{trig['set_layout']}', [$event])",
            ):
                v3.VBtn("MPR", value="MPR")
                v3.VBtn("MPR + 3D", value="MPR + 3D")
        with ui.drawer as drawer:
            drawer.width = 320
            v3.VProgressLinear(indeterminate=True, v_if="loading")
            html.Div("Window / level (T1w)", classes="px-4 pt-3 text-caption")
            v3.VRangeSlider(
                v_model=("window_level_range", [0, 1]), min=("wl_range[0]",), max=("wl_range[1]",),
                hide_details=True, classes="px-4",
                update_modelValue=f"trigger('{trig['set_window_level']}', [$event[1] - $event[0], ($event[1] + $event[0]) / 2])",
            )
            with v3.VList(density="compact"):
                with v3.VListGroup(v_for="layer in layers", key="layer.name", value=("layer.name",)):
                    with v3.Template(v_slot_activator="{ props }"):
                        v3.VListItem(v_bind="props", title=("layer.name",))
                    with v3.VListItem():
                        v3.VSwitch(
                            label="visibile", model_value=("layer.visible",), density="compact", hide_details=True,
                            update_modelValue=f"layer.visible = $event; trigger('{trig['set_visible']}', [layer.name, $event])",
                        )
                        v3.VSlider(
                            label="opacita'", model_value=("layer.opacity",), min=0, max=1, step=0.05,
                            hide_details=True, density="compact",
                            update_modelValue=f"layer.opacity = $event; trigger('{trig['set_opacity']}', [layer.name, $event])",
                        )
                    # legenda: colore + nome per ogni etichetta (trame-slicer non la offre)
                    v3.VListItem(
                        v_for="seg in layer.legend", key="seg.segment_id", density="compact",
                        title=("`${seg.value} ${seg.name}`",),
                        prepend_icon="mdi-square", base_color=("seg.color",),
                    )
        with ui.content:
            layout_manager.initialize_layout_grid(ui)
    return ui
