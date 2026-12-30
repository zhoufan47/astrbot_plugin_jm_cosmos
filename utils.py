def validate_comic_id(comic_id: str) -> bool:
    return comic_id.isascii() and comic_id.isdigit() and len(comic_id) <= 10
