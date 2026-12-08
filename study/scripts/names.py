"""Names used in the report and figures for each design id.

The ids are the design names in configs/config.study.py and the "config"
column of data/*.csv.
"""

DESIGN_NAMES = {
    "SEQ": "SEQ (sequential)",
    "SGL": "SGL (single global lock)",
    "GL": "GL (lock via HTM fallback)",
    "PCL": "PCL (per-cluster locks)",
    "HTM": "HTM (requester-wins)",
    "RS": "HTM (requester-stalls)",
    "CHATS": "HTM (forwarding)",
    "CHATS_NOFWD": "HTM (forwarding, fwd off)",
    "CHATS_NOPRIO": "HTM (forwarding, no priority)",
    "CHATS_R6": "HTM (forwarding, 6 retries)",
    "STRICT": "HTM (strict tracking)",
    "OVF1": "HTM (overflow tracking)",
    "HTM_L1S": "HTM (requester-wins), 128 KiB L1",
    "OVF1_L1S": "HTM (overflow tracking), 128 KiB L1",
}
