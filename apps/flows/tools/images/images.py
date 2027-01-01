"""
Тулы универсального image gen API в flow.

images_generate — capability images.generate (prompt → file_ids);
images_edit — capability images.edit (prompt + references → file_ids).
"""



from apps.flows.src.tools.sandbox_tool import sandbox_tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.clients.image_gen import ImagesEditArgs, ImagesGenerateArgs

images_generate = sandbox_tool(
    timeout_seconds=None,
    present_files=True,
    name="images_generate",
    description=(
        "Generate images from a text prompt via universal image API "
        "(AICapability.IMAGE_GEN). Returns files[]={file_id, url, content_type, "
        "original_name} (+bytes_b64 when include_bytes_b64); produced files are "
        "also added to state.files. Optional hints: count, aspect_ratio 'W:H', "
        "image_size 1K/2K/4K, output_format, seed, negative_prompt — "
        "unsupported hints fail with unsupported_parameter."
    ),
    tags=["images"],
    parameters_model=ImagesGenerateArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
    effects=["create"],
    confirmation_floor="preview",
)


images_edit = sandbox_tool(
    timeout_seconds=None,
    present_files=True,
    name="images_edit",
    description=(
        "Edit images from a prompt plus reference images via "
        "universal image API (AICapability.IMAGE_EDIT). references[] items are "
        "{file_id} or {file_id, page} — a PDF page is rasterized to an image "
        "first. Cropping and instruction edits are prompt-driven; there is no "
        "bbox. Returns files[]={file_id, url, content_type, original_name} "
        "(+bytes_b64); produced files are also added to state.files."
    ),
    tags=["images"],
    parameters_model=ImagesEditArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
    effects=["create"],
    confirmation_floor="preview",
)
