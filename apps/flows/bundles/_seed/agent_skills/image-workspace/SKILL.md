---
name: image-workspace
description: Generate or edit images and crop selected regions of platform attachments.
allowed-tools: images_edit images_generate files_locate_image_regions files_materialize_image_regions
---

# Image Workspace

1. For editing, identify the intended source image and the parts to keep. Use the configured provider and preserve the input file.
2. For crops resolve the page and normalized bounding boxes. Use dish-photo extraction only for its supported menu use case.
3. Return the output file references. Do not paste binary or base64 content into chat. If no provider is configured, explain the missing connection.
