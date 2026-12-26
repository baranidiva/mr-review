def paginate(items, page, page_size=20):
    """Return one page of items. `page` is 1-based: page=1 is the first page."""
    if page < 1:
        raise ValueError("page must be >= 1")
    start = page * page_size
    end = start + page_size
    return items[start:end]
