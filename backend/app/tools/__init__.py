"""Import all Phase 1–6 tool modules so they register themselves with the global ToolRegistry."""

# Phase 1 MVP
from . import pdf_to_word  # noqa: F401
from . import merge_pdfs  # noqa: F401
from . import pdf_page_extractor  # noqa: F401

# Phase 2 Converters (Pure Python)
from . import images_to_pdf  # noqa: F401
from . import pdf_to_images  # noqa: F401
from . import image_format_swapper  # noqa: F401
from . import tabular_converter  # noqa: F401
from . import markdown_to_pdf  # noqa: F401

# Phase 2 PDF Lifehacks (Pure Python)
from . import pdf_compressor  # noqa: F401
from . import pdf_page_rotator_deleter  # noqa: F401
from . import pdf_splitter  # noqa: F401
from . import pdf_password  # noqa: F401
from . import pdf_watermark  # noqa: F401
from . import pdf_extract_assets  # noqa: F401

# Phase 3 Image & Media Hacks
from . import image_resizer_compressor  # noqa: F401
from . import exif_stripper  # noqa: F401
from . import image_collage  # noqa: F401

# Phase 3 Files & Folder Cleanup
from . import smart_bulk_renamer  # noqa: F401
from . import downloads_auto_sorter  # noqa: F401
from . import duplicate_file_finder  # noqa: F401
from . import empty_junk_cleaner  # noqa: F401
from . import quick_zip_batch  # noqa: F401

# Phase 3 Text, Study & Quick Utilities
from . import qr_generator  # noqa: F401

# Phase 4 External-Binary Tools
from . import video_to_media  # noqa: F401
from . import office_to_pdf  # noqa: F401
from . import pdf_ocr  # noqa: F401

# Phase 5 Expanded Converters & PDF Lifehacks
from . import pdf_to_excel  # noqa: F401
from . import pdf_to_pptx  # noqa: F401
from . import pdf_crop  # noqa: F401
from . import pdf_reorder_insert  # noqa: F401
from . import pdf_number_pages  # noqa: F401
from . import pdf_add_text  # noqa: F401
from . import pdf_form_fill_sign  # noqa: F401
from . import pdf_redact  # noqa: F401
from . import pdf_metadata_cleaner  # noqa: F401
from . import pdf_compare  # noqa: F401
from . import pdf_nup_booklet  # noqa: F401
from . import pdf_repair_flatten  # noqa: F401
from . import pdf_grayscale_print  # noqa: F401

# Phase 5 Image, Video, Privacy & Study Tools
from . import id_passport_photo  # noqa: F401
from . import id_card_scanner  # noqa: F401
from . import image_blur_pixelate  # noqa: F401
from . import video_toolkit  # noqa: F401
from . import disk_space_analyzer  # noqa: F401
from . import file_encrypt_decrypt  # noqa: F401
from . import checksum_verifier  # noqa: F401
from . import arabic_text_fixer  # noqa: F401
from . import exam_worksheet_generator  # noqa: F401

# Phase 6 Heavy On-Demand Plugins & Screen OCR
from . import background_remover  # noqa: F401
from . import offline_transcriber  # noqa: F401
from . import screen_region_ocr  # noqa: F401
