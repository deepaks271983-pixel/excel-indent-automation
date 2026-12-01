"""
D365 Reporting Automation
=========================

Microsoft Dynamics 365 Finance & Operations-ൽ നിന്ന് Export ചെയ്ത Excel
ഫയലുകൾ മാത്രം വായിച്ച് (D365-ലേക്ക് നേരിട്ട് connect ചെയ്യുന്നില്ല)
Sales, Stock റിപ്പോർട്ടുകളും Dashboard-ഉം ഉള്ള ഒരു പുതിയ Excel ഫയൽ ഉണ്ടാക്കുന്നു.

Modules:
    config      — D365 കോളം പേരുകളും (aliases) സ്ഥിര മൂല്യങ്ങളും
    loader      — Excel വായന (read-only), header കണ്ടെത്തൽ, കോളം normalize
    validation  — Missing / Duplicate / തെറ്റായ ഡാറ്റ പരിശോധന
    reports     — Pandas ഉപയോഗിച്ചുള്ള എല്ലാ കണക്കുകളും
    excel_writer— OpenPyXL ഉപയോഗിച്ച് പ്രൊഫഷണൽ Excel റിപ്പോർട്ട്
    sample_data — പരീക്ഷണത്തിനുള്ള D365-style sample exports
    cli         — Command line program
"""

__version__ = "1.0.0"
