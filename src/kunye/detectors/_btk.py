"""Turkish numbering-plan tables.

Source: BTK (Bilgi Teknolojileri ve İletişim Kurumu), Ulusal Numaralandırma Planı,
https://www.btk.gov.tr/ulusal-numaralandirma-plani: the ``CN<code>.xls`` files
(geographic numbers), ``MN.xls`` (Mobil Numaralar) and ``SMSH.xls`` (Sanal Mobil Şebeke
Hizmet Numaraları), report date 12.12.2026, retrieved 2026-12-13. Only blocks marked
"Kullanılıyor" (in use) are listed. Refresh when BTK allocates new blocks.
"""

from __future__ import annotations

# Written as one string, in BTK's order, so it can be compared with the source at a glance.
GEOGRAPHIC_AREA_CODES: frozenset[str] = frozenset(
    """
    212 216 222 224 226 228 232 236 242 246 248 252 256 258 262 264 266 272 274 276
    282 284 286 288 312 318 322 324 326 328 332 338 342 344 346 348 352 354 356 358
    362 364 366 368 370 372 374 376 378 380 382 384 386 388 412 414 416 422 424 426
    428 432 434 436 438 442 446 452 454 456 458 462 464 466 472 474 476 478 482 484
    486 488
    """.split()  # noqa: SIM905
)

MOBILE_PREFIXES: frozenset[str] = frozenset(
    [
        "501",
        "505",
        "506",
        "507",
        *(str(code) for code in range(530, 540)),
        *(str(code) for code in range(540, 550)),
        "551",
        "552",
        "553",
        "554",
        "555",
        "559",
        "562",
        "564",
        # Blocks in use inside otherwise unallocated 3-digit ranges
        "5720",
        "5721",
        "5722",
        "5723",
        "5740",
        "5741",
        "5742",
        "5754",
        "5755",
        "5757",
        "5822",
        # Virtual mobile network operators (SMSH.xls)
        "51616",
        "56161",
    ]
)
