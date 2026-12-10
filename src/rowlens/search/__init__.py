"""Search execution, reader adoption and compatible lookups."""
from .consumers import bind, current, decode_pointers, describe_switch, occupancy, promote, protected_blobs, wire_pointers
from .engine import Search, batch_retrieve, compare_indexes, explain, request_set, kind, retrieve
