def _bbox(block):
    box = block.get("bbox")
    if not box or len(box) < 4:
        return None
    try:
        return tuple(float(v) for v in box[:4])
    except (TypeError, ValueError):
        return None


def block_centroid(block):
    box = _bbox(block)
    if not box:
        return 0.0, 0.0
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def group_blocks_by_vertical_proximity(blocks, tolerance=28):
    """Group nearby blocks without merging distant columns just by x proximity."""
    ordered = sorted(
        [b for b in blocks if _bbox(b)],
        key=lambda b: (block_centroid(b)[1], _bbox(b)[0]),
    )
    groups = []
    for block in ordered:
        box = _bbox(block)
        cx, cy = block_centroid(block)
        target = None
        for group in reversed(groups[-8:]):
            gx0, gy0, gx1, gy1 = group["bbox"]
            overlap = min(box[2], gx1) - max(box[0], gx0)
            gap = box[1] - gy1
            # Require actual horizontal overlap; do not join nearby columns.
            if overlap > 0 and -8 <= gap <= tolerance:
                target = group
                break
        if target is None:
            groups.append({"blocks": [block], "bbox": list(box), "text": str(block.get("text") or "")})
        else:
            target["blocks"].append(block)
            target["bbox"] = [
                min(target["bbox"][0], box[0]), min(target["bbox"][1], box[1]),
                max(target["bbox"][2], box[2]), max(target["bbox"][3], box[3]),
            ]
            target["text"] = "\n".join(x for x in [target["text"], str(block.get("text") or "")] if x)
    return groups


def analyse_text_layout(page):
    blocks = page.get("blocks") or []
    return group_blocks_by_vertical_proximity(blocks)
