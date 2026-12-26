"""Names of the short-lived caches built from the catalog, kept in one place so they can be dropped on change."""


def run_info_key(run_id):
    """Schedule of a run, used by the waiting room."""
    return f"wr:runinfo:{run_id}"


def run_layout_key(run_id):
    """Schedule and coach layout of a run, used by holds and bookings."""
    return f"bk:layout:{run_id}"
