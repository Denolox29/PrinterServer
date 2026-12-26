from .profile import PrinterProfile


PROFILES = {
    "generic-80": PrinterProfile(
        name="Generic 80 mm",
        paper_width=80,
        characters_per_line=42,
        codepage="CP858",
        default_cut="PART",
    ),

    "generic-58": PrinterProfile(
        name="Generic 58 mm",
        paper_width=58,
        characters_per_line=32,
        codepage="CP858",
    ),
}