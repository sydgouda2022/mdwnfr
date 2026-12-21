"""Canonical object flow and recursive level layout. Owns placement and reflow."""
from __future__ import annotations

import json
from copy import deepcopy
from functools import lru_cache
from math import ceil

from .cartouches import CartoucheError, typeset_cartouche
from .document import (
    SURFACES,
    DocumentError,
    assert_document,
    asset_mask,
    register_document,
    validated_margins,
)
from .geometry import document_grid, word_ink_color, writing_scale
from .layout_geometry import (
    LAYOUT_PARAMETERS,
    _adaptive_candidates,
    _anchor_word_ink,
    _artwork_dimensions,
    _cached_quadrat,
    _linked_word_direction,
    _logical_auto_flip,
    _physical_auto_flip,
    _quadrat_object_payload,
    column_width_mm,
    fixed_page_column_grid,
    linked_text_conflict,
)
from .layout_pages import _pack_pages
from .quadrat import (
    _shape_ratio,
    expand_internal,
    expand_to_ink_bottom,
    gap_for_column,
)
from .silhouette import (
    cartouche_object_mask,
    free_sectors,
    free_word_starts,
    silhouettes_collide,
    solid_object_mask,
    union_object_mask,
)
from .stage import aligned_top
from .tables import TableError, paginate_table, typeset_table


def _sector_trials(entries, obstacles, left, top, bottom, gap, bound):
    """Reuse the vertical free intervals for all spacing trials in a sector.

    Justification translates each row vertically. Its horizontal ink footprint
    never changes. Sample the exact same masks once, and fall back to the
    rounded projection for any trial touching a clearance tolerance.
    """
    if not obstacles:
        # With no jumps each eligible sign adds one share before the last
        # row. Rounded per-word corrections can differ by 5e-11 mm each.
        final = entries[-1][1]
        natural_end = (entries[0][2] + sum(q.height for _, q, _ in entries[:-1])
                       + max(g.y + g.height for g in final.signs))
        count = sum(len(q.signs) for _, q, _ in entries)
        eligible = count - len(final.rows[-1])
        guard = 1e-9 * (1 + count)

        def clear_trial(share):
            difference = natural_end + share * eligible - (bound + 1e-5)
            return difference < 0 if abs(difference) > guard else None

        return clear_trial

    words = []
    signs = 0
    for item, shape, original_y in entries:
        bold = max(g.font_size for g in shape.signs) * .006 if item.get('bold') else 0.
        offsets = []
        prior = 0
        for row in shape.rows:
            for j in row:
                glyph = shape.signs[j]
                x = left + glyph.x
                for aid, mask, w, h, ox, flip, oy in obstacles:
                    free = free_sectors(aid, mask=mask, image_width=w, image_height=h,
                                        x_offset=ox, slot_left=x, slot_right=x + glyph.width,
                                        top=top, bottom=bottom, clearance=gap + bold,
                                        flip=flip, image_top=oy)
                    intervals = [(a - glyph.y, min(b, bottom - bold, bound)
                                  - glyph.y - glyph.height) for a, b in free]
                    offsets.append((prior, intervals))
            prior += len(row)
        words.append((original_y, shape.height, prior, offsets))
        signs += prior

    # The exact test admits 1e-5 mm at the boundary. Include its full
    # tolerance plus a guard for ten-decimal spacing and accumulation.
    guard = 1.01e-5 + 1e-9 * signs

    def trial(share):
        cursor = words[0][0]
        uncertain = False
        for start, height, count, offsets in words:
            y = max(start, cursor)
            for prior, intervals in offsets:
                position = y + prior * share
                for a, b in intervals:
                    if a - guard <= position <= b + guard:
                        # A row at the paper's top cannot move upwards.
                        if (position <= a + guard and a > top) or position >= b - guard:
                            uncertain = True
                        break
                else:
                    return False
            cursor = y + height + count * share
        return None if uncertain else True

    return trial


def _layout(doc: dict, glyph_metrics: dict | None,
            previous: tuple[dict, dict, dict | None] | None,
            compact: bool = False, *, register_projection: bool = False,
            text_prefix: list[dict] | None = None, start_index: int = 0,
            reserved_objects: dict | None = None, protect_objects: bool = True,
            lane_cache=None, validated=False) -> tuple[dict, dict]:
    """Object-sequence compositor.

    Persistent document objects know nothing about pages or columns. A single
    placement cursor traverses the ordered stream. Every non-word object adds
    one silhouette to the current page; every quadrat is fitted against the
    same silhouette set. Column and page membership are derived projections,
    never properties of document objects.
    """
    if not validated:
        assert_document(doc, register_projection=register_projection)
    metrics = glyph_metrics or {}
    surface = doc['surface']
    papyrus = surface == 'papyrus'
    margins = validated_margins(doc)
    width = column_width_mm(doc['font_size_pt']) * writing_scale(doc)
    if papyrus:
        page_width, page_height, capacity = 0.0, float(doc['papyrus_height_mm']), None
        # A fixed register has a real horizontal boundary even though its
        # internal stream is papyrus. Fit its grid to that boundary using
        # the same remainder-sharing rule as a fixed sheet. Keep the
        # continuous stream (no pagination or silently discarded columns).
        limit = doc.get('_register_width_limit_mm') if register_projection else None
        if limit is not None:
            available = limit - margins['left'] - margins['right']
            if available >= width:
                _, width = fixed_page_column_grid(available, width)
    else:
        page_width, page_height = SURFACES[surface]
        usable_width = page_width - margins['left'] - margins['right']
        capacity, width = fixed_page_column_grid(usable_width, width)
    gap = gap_for_column(width)
    top = margins['top']
    bottom = page_height - margins['bottom']
    usable_height = bottom - top
    if usable_height <= 0:
        raise DocumentError('No writing region remains inside the margins')

    stats = dict(mode='object_stream', reused_prefix_columns=0,
                 reused_suffix_columns=0, computed_columns=0,
                 composed_quadrats=0, start_index=0)
    if previous is not None:
        before, old, old_metrics = previous
        if (doc['id'] == before.get('id')
                and all(doc.get(key) == before.get(key) for key in LAYOUT_PARAMETERS)
                and doc['items'] == before.get('items')
                and metrics == (old_metrics or {})
                and old.get('document_id') == doc['id']):
            result = deepcopy(old)
            result['revision'] = doc['revision']
            stats['mode'] = 'unchanged'
            stats['reused_prefix_columns'] = sum(len(p['columns']) for p in old['pages'])
            stats['start_index'] = len(doc['items'])
            return result, stats

    # One object stream, one spatial cursor, one obstacle registry.
    columns = deepcopy(text_prefix) if text_prefix else []
    if columns:
        stats.update(mode='papyrus_text_prefix',reused_prefix_columns=len(columns),start_index=start_index)
    # First pass chooses object anchors against other protected objects.
    # Only if preceding ink blocks a chosen anchor, repeat the SAME text
    # compositor with every protected silhouette already reserved.
    priority = (protect_objects and papyrus and doc.get('style_profile') is not None
                and text_prefix is None and reserved_objects is None)
    reserved = {} if priority else None
    reserved_obstacles = []
    needs_protected_reflow = False
    # Once a protected second pass is certain, ordinary floating anchors
    # depend on slots and other figures only. Inline names still need the
    # preceding justified ink to decide whether to advance to another lane.
    can_probe = priority and not any(o['type'] == 'cartouche' for o in doc['items'])
    nested_masks = {} if reserved_objects is None else dict(reserved_objects['masks'])
    obstacles = [] if reserved_objects is None else list(reserved_objects['obstacles'])
    relations = [r for r in doc.get('relations') or [] if not r.get('pending')]
    objects = {obj['id']:obj for obj in doc['items']}
    # Flow links preserve semantic ownership without allocating a second
    # writing system. Only explicitly positioned labels are geometric children.
    flow_links = {r['source_id']:r['target_id'] for r in relations if r.get('flow')}
    anchored = [r for r in relations if not r.get('flow')]
    linked_sources = {r['source_id'] for r in anchored}
    children = {}
    for relation in anchored:
        children.setdefault(relation['target_id'], []).append(relation)
    stream = doc['items']
    if flow_links:
        # Schedule a linked figure no later than the first word of its range.
        # Keep every word in its original reading order. A nested graphical
        # owner travels with its root, rather than being drawn twice.
        parents = {r['source_id']:r['target_id'] for r in anchored}
        def root_of(ident):
            while ident in parents:
                ident = parents[ident]
            return ident
        index = {item['id']:i for i,item in enumerate(stream)}
        first = {}
        for source,target in flow_links.items():
            root = root_of(target)
            first[root] = min(first.get(root,index[root]),index[source],index[root])
        scheduled = {}
        for root,at in first.items():
            if at < index[root]:
                scheduled.setdefault(at,[]).append(root)
        moved = {ident for roots in scheduled.values() for ident in roots}
        stream = [item for i,obj in enumerate(stream)
                  for item in ([objects[ident] for ident in sorted(scheduled.get(i,()),key=index.get)]
                               + ([] if obj['id'] in moved else [obj]))]
    # Completed word ink is indexed by reading slot. Artwork anchor trials
    # consult only slots touching its horizontal footprint, without changing
    # any silhouette/collision checks or persisted geometry.
    word_ink_by_slot = {}
    # Legal ink origins depend on the current obstacle set, slot and spelling,
    # not the advancing word cursor. Reuse them across repeated words.
    origin_cache = {}
    word_shapes = {}
    slot = len(columns)  # restart only at certified complete text-only lanes
    pending = []             # (object, quadrat, y) in one reading-order lane
    trailing_frames = []     # (column seed, obstacle index) since last word
    adaptive=papyrus and doc.get('style_profile') is not None
    variants={}              # chosen row plans for this lane only
    lane_start = top
    lane_cursor = top
    warnings = []

    # A pass with all figures reserved sees different ink than the pass
    # that finds their anchors. Never share lane proofs between the two.
    cached = building = None
    if lane_cache is not None:
        phase = 'reserved' if reserved_objects is not None else 'stream'
        cached = lane_cache[0].get(phase, {})
        building = lane_cache[1][phase] = {}
        stats.update(replayed_lanes=0, reused_justifications=0)
    run_start = None

    # Every candidate spelling in the lane sees the same obstacle field.
    # Forget the answer on page turns and whenever a frame moves or arrives.
    current_lane = None
    def obstacles_at(index):
        nonlocal current_lane
        if current_lane is not None and current_lane[0] == index:
            return current_lane[1]
        left = index * width
        nearby = [ob for ob in obstacles if ob[4] - gap < left + width
                  and ob[4] + ob[2] + gap > left]
        current_lane = (index, nearby)
        return nearby

    def reset_origins():
        nonlocal current_lane
        current_lane = None
        origin_cache.clear()

    def replay_lane(record):
        nonlocal slot
        if 'seed' in record:
            columns.append(record['seed'])
            word_ink_by_slot[slot] = record['ink']
        building[slot] = record
        slot += 1

    def reuse_run(index):
        # The first word that overflows a lane can change the grouping of
        # its predecessor. Require that lookahead (or exact EOF) as well.
        record = cached.get(slot)
        if not record or 'run' not in record:
            return 0
        if 'seed' not in record and not (can_probe and needs_protected_reflow):
            return 0
        run = record['run']
        end = index + len(run)
        if (stream[index:end] != run or
                (stream[end] if end < len(stream) else None) != record['next'] or
                obstacles_at(slot) != record['nearby']):
            return 0
        replay_lane(record)
        stats['replayed_lanes'] += 1
        return len(run)

    def quadrat_for(item):
        signs=tuple(item['signs'])
        if signs in word_shapes:
            return word_shapes[signs]
        ratios = tuple(_shape_ratio(sign, metrics) for sign in signs)
        before = _cached_quadrat.cache_info().misses
        shape = _cached_quadrat(signs, width, ratios)
        stats['composed_quadrats'] += _cached_quadrat.cache_info().misses - before
        if len(word_shapes)>=4096:
            word_shapes.clear()
        word_shapes[signs]=shape
        return shape

    def clear_page():
        nonlocal slot, obstacles, word_ink_by_slot
        slot = 0
        obstacles = []
        word_ink_by_slot = {}
        reset_origins()

    def align_trailing_frames():
        """Move a closing run of inline names as a unit, keeping its text rigid.

        The word compositor will distribute the released space above the run.
        Leave manually placed objects alone and never move through other ink.
        """
        shift = bottom - lane_cursor
        if shift <= 1e-7:
            return None
        moving = {index for _, index in trailing_frames}
        first = obstacles[trailing_frames[0][1]]
        left, right, start = first[4], first[4] + first[2], first[6]

        def in_path(x, y, w, h):
            return (x < right + gap and x + w > left - gap
                    and y < bottom + gap and y + h > start - gap)

        # Use the full swept rectangle, including the clearance on each side.
        # Contact with a protected illustration keeps the old placement.
        if any(in_path(x,y,w,h) for i,(_,_,w,h,x,_,y) in enumerate(obstacles)
               if i not in moving):
            return None
        if any(in_path(*box) for box in _anchor_word_ink(
                word_ink_by_slot, left, right-left, gap, width)):
            return None

        for seed, index in trailing_frames:
            obstacle = obstacles[index]
            y = obstacle[6] + shift
            obstacles[index] = (*obstacle[:6], y)
            seed['text_top'] = round(y, 5)
            seed['text_bottom'] = round(y + obstacle[3], 5)
            pos = seed['placements'][0]
            if compact:
                seed['placements'][0] = (pos[0], round(y, 5), *pos[2:])
            else:
                pos['y'] = round(y, 5)
        reset_origins()
        return start + shift - gap

    def finish_lane(overflow=False):
        """Justify each uninterrupted text sector without crossing artwork.

        An illustration may divide a single reading column into distinct
        upper/lower sectors. Justifying the whole column with one shared
        adjustment leaves those sectors loose whenever a glyph in any one
        sector reaches the illustration. Each run instead uses its own legal
        whitespace budget, preserving sign size and document order.
        """
        nonlocal pending, slot, lane_cursor
        text_limit = bottom
        if overflow and pending and trailing_frames:
            limit = align_trailing_frames()
            if limit is not None:
                text_limit = limit
        trailing_frames.clear()
        if not pending:
            return
        left = slot * width
        clearance = gap
        nearby = obstacles_at(slot)
        record = None
        if building is not None:
            record = {'nearby': nearby}
            if run_start is not None and (index_in_stream == len(stream)
                                          or stream[index_in_stream]['type'] == 'word'):
                record.update(run=stream[run_start:index_in_stream],
                              next=stream[index_in_stream] if overflow else None)
            else:
                # An object event interrupted this lane. Re-evaluate the
                # event, then reuse only the expensive justification if all
                # natural origins, row choices, bounds and masks still agree.
                inputs = (pending, variants.copy(), overflow, text_limit)
                prior = cached.get(slot)
                if (prior and prior.get('inputs') == inputs and
                        prior['nearby'] == nearby):
                    replay_lane(prior)
                    stats['reused_justifications'] += 1
                    pending = []
                    variants.clear()
                    lane_cursor = top
                    return
                record['inputs'] = inputs

        if can_probe and needs_protected_reflow:
            # These first-pass glyphs will never be painted or tested by
            # an inline object. Keep the proven break, not a false blank
            # column. The reserved pass still solves every ink constraint.
            if record is not None and 'run' in record:
                building[slot] = record
            pending = []
            variants.clear()
            lane_cursor = top
            slot += 1
            return

        # A genuine jump in word origin represents artwork-separated sectors.
        # Tiny (five-decimal) serialization differences do not create sectors.
        sectors = []
        for entry in pending:
            if (not sectors or entry[0].get('heading') != sectors[-1][-1][0].get('heading')
                    or entry[2] > sectors[-1][-1][2] + sectors[-1][-1][1].height + .001):
                sectors.append([entry])
            else:
                sectors[-1].append(entry)

        def project_sector(entries, share):
            cursor = entries[0][2]
            final_gap = entries[-1][1].flexible_gaps[-1]
            for index, (item, quadrat, original_y) in enumerate(entries):
                terminal = index == len(entries) - 1
                eligible = len(quadrat.signs) - (
                    len(quadrat.rows[-1]) if terminal else 0)
                correction = round(share * eligible -
                                   (final_gap if terminal else 0.0), 10)
                shape = (expand_to_ink_bottom(quadrat, correction)
                         if terminal else expand_internal(quadrat, correction))
                origin = max(original_y, cursor) if nearby else cursor
                # A failed trial can stop at its first collision. Do not
                # build the rest of the sector for each binary search step.
                yield item, shape, origin, correction
                cursor = origin + shape.height

        def sector_safe(positioned, upper_bound):
            for item, shape, origin, _ in positioned:
                ink_bottom = origin + max(g.y + g.height for g in shape.signs)
                if ink_bottom > upper_bound + 1e-5:
                    return False
                if nearby:
                    allowed = free_word_starts(shape, column_left=left,
                        top=top, bottom=bottom, clearance=clearance,
                        obstacles=nearby, ink_expansion=(
                            max(g.font_size for g in shape.signs) * .006
                            if item.get('bold', False) else 0.0))
                    if not any(a - 1e-5 <= origin <= b + 1e-5
                               for a, b in allowed):
                        return False
            return True

        projected = []
        expanded = False
        for index, entries in enumerate(sectors):
            # No glyph in one sector may consume the next sector's origin.
            bound = (sectors[index + 1][0][2] if index + 1 < len(sectors)
                     else text_limit)
            final_quadrat = entries[-1][1]
            final_ink = (entries[-1][2] + final_quadrat.height -
                         final_quadrat.flexible_gaps[-1])
            eligible = (sum(len(quadrat.signs) for _, quadrat, _ in entries) -
                        len(final_quadrat.rows[-1]))
            target = (max(0.0, bound - final_ink) / eligible
                      if overflow and eligible > 0 else 0.0)
            # A completed column is justified to its legal lower boundary.
            # Preserve glyph sizes and constrain expansion by the same
            # silhouette checks; the final incomplete lane stays natural.
            trial = (_sector_trials(entries, nearby, left, top, bottom, gap, bound)
                     if not nearby and target > 0 else None)

            def fits(amount):
                decision = trial(amount) if trial is not None else None
                if decision is None:
                    return sector_safe(project_sector(entries, amount), bound)
                return decision

            share = target
            if share > 0 and not fits(share):
                # Artwork collision can be nonuniform by height. Find the
                # first legal limit without making the whole column rigid.
                if nearby:
                    trial = _sector_trials(entries, nearby, left, top, bottom, gap, bound)
                lo, hi = 0.0, share
                for _ in range(24):
                    mid = (lo + hi) / 2
                    if fits(mid):
                        lo = mid
                    else:
                        hi = mid
                share = lo
            if share > 1e-7:
                expanded = True
            projected.extend(project_sector(entries, share))

        aligned = (expanded and abs(
            projected[-1][2] +
            max(g.y + g.height for g in projected[-1][1].signs) - bottom) < 1e-3)
        if aligned:
            # Source and compact views both serialize origins to five places.
            # Align the last visible ink exactly instead of leaving a 0.00005
            # millimetre round-off at the rigid paper boundary.
            item, shape, _, correction = projected[-1]
            projected[-1] = (item, shape, round(bottom - shape.height, 5),
                             correction)
        sector_terminal_ids = [entries[-1][0]['id'] for entries in sectors]
        placements = []
        runs = []
        previous_end = None
        for item, shape, origin, correction in projected:
            if compact:
                placements.append((item['id'], round(origin, 5),
                                   round(shape.height, 5), round(correction, 10)))
            else:
                placements.append({'id': item['id'], 'type': 'word',
                    'signs': item['signs'], 'color': word_ink_color(item),
                    **({'heading':item['heading']} if 'heading' in item else {}),
                    'bold': item.get('bold', False), 'y': round(origin, 5),
                    'height': round(shape.height, 5),
                    'quadrat': _quadrat_object_payload(item, shape)})
            ink_top = origin + min(g.y for g in shape.signs)
            ink_bottom = origin + max(g.y + g.height for g in shape.signs)
            if previous_end is None or ink_top > previous_end + 1e-4:
                runs.append([ink_top, ink_bottom])
            else:
                runs[-1][1] = max(runs[-1][1], ink_bottom)
            previous_end = origin + shape.height
            for glyph in shape.signs:
                word_ink_by_slot.setdefault(slot, []).append(
                    (left + glyph.x, origin + glyph.y,
                     glyph.width, glyph.height))
        columns.append({'placements': placements, 'kind': 'words', 'span': 1,
            'text_top': round(projected[0][2], 5),
            'text_bottom': round(runs[-1][1], 5),
            'text_runs': [(round(a, 5), round(b, 5)) for a, b in runs],
            'terminal_gap_removed': True,
            'sector_terminal_ids': sector_terminal_ids,
            **({'adaptive_variants':{item['id']:variants[item['id']] for item,_,_,_ in projected if item['id'] in variants}} if variants else {}),
            **({'symbol_gap_justify': True} if expanded else {}),
            **({'ink_bottom_aligned': True} if aligned else {})})
        if record is not None:
            record.update(seed=columns[-1], ink=word_ink_by_slot[slot])
            building[slot] = record
        stats['computed_columns'] += 1
        pending = []
        variants.clear()
        lane_cursor = top
        slot += 1

    def advance_lane(overflow=False):
        nonlocal lane_start,lane_cursor,slot
        if pending:
            finish_lane(overflow)
        else:
            trailing_frames.clear()
            # An enclosure can fill a lane without any ordinary words.
            columns.append({'placements':[],'kind':'words','span':1,
                            'text_top':top,'text_bottom':top})
            stats['computed_columns']+=1
            slot+=1
        if capacity is not None and slot>=capacity:
            clear_page()
        lane_start=top
        lane_cursor=top

    def word_origins(shape,item):
        """Legal ink origins reused until the obstacle field changes."""
        bold=bool(item.get('bold',False))
        # With no obstacles the same shape has identical limits in every
        # lane. Keep the shape alive while using its identity as a fast key.
        nearby=obstacles_at(slot)
        key=(slot if nearby else None,id(shape),bold)
        cached=origin_cache.get(key)
        if cached is not None:
            return cached[1]
        lane_x=slot*width
        clearance=gap
        allowed=free_word_starts(shape,column_left=lane_x,
            top=top,bottom=bottom,clearance=clearance,obstacles=nearby,
            ink_expansion=max((g.font_size for g in shape.signs),default=0)*.006
                          if bold else 0)
        if len(origin_cache)>=1024:
            origin_cache.clear()
        origin_cache[key]=(shape,allowed)
        return allowed

    def alternatives(item):
        signs=tuple(item['signs'])
        ratios=tuple(_shape_ratio(sign,metrics) for sign in signs)
        return _adaptive_candidates(signs,width,ratios)

    def first_origin(shape,item,start):
        for a,b in word_origins(shape,item):
            origin = a if start < a else start
            if origin <= b + 1e-7:
                return origin
        return None

    def legal_at(shape,item,origin):
        return any(a-1e-6<=origin<=b+1e-6 for a,b in word_origins(shape,item))

    def insert_word(item):
        nonlocal lane_cursor,slot,run_start
        shape=quadrat_for(item)
        if shape.height>usable_height+1e-8 and not adaptive:
            raise DocumentError('Quadrat exceeds writing height; reduce font size')
        if adaptive and shape.height>usable_height+1e-8 and not any(
                candidate.height<=usable_height+1e-8 for _,_,candidate in alternatives(item)):
            raise DocumentError('No legal whole-word grouping fits the writing height; reduce font size')
        while True:
            if capacity is not None and slot>=capacity:
                clear_page()
            # Natural grouping wins unless a nearby boundary would force a
            # jump. Try one changed word, not a global reshuffle of the lane.
            chosen=first_origin(shape,item,lane_cursor)
            chosen_shape=shape
            plan=None
            if adaptive and (chosen is None or chosen>lane_cursor+gap+1e-6):
                choices=[]
                for cost,code,candidate in alternatives(item):
                    if candidate.height>=shape.height-1e-8:continue
                    origin=first_origin(candidate,item,lane_cursor)
                    if origin is not None and (chosen is None or origin<chosen-gap+1e-6):
                        choices.append((cost,origin,abs(candidate.height-shape.height),0,code,candidate,None))
                if pending and not trailing_frames and pending[-1][0]['id'] not in variants:
                    previous,old,old_y=pending[-1]
                    # Only the immediately preceding word in this same lane
                    # may be regrouped; preserve its origin and all prior words.
                    for cost,code,candidate in alternatives(previous):
                        if candidate.height>=old.height-1e-8 or not legal_at(candidate,previous,old_y):continue
                        start=round(old_y+candidate.height,5)
                        origin=first_origin(shape,item,start)
                        if origin is None or origin>start+1e-5:continue
                        if chosen is None or origin<chosen-gap+1e-6:
                            choices.append((cost,origin,abs(candidate.height-old.height),1,code,shape,candidate))
                if choices:
                    _,chosen,_,kind,code,chosen_shape,previous_shape=min(choices,key=lambda v:v[:5])
                    if kind==0:plan=code
                    else:
                        previous,_,old_y=pending[-1]
                        pending[-1]=(previous,previous_shape,old_y)
                        variants[previous['id']]=list(code)
            if chosen is not None:
                if plan is not None:variants[item['id']]=list(plan)
                trailing_frames.clear()
                if building is not None and not pending:
                    run_start = index_in_stream if lane_cursor == top else None
                pending.append((item,chosen_shape,round(chosen,5)))
                lane_cursor=round(chosen+chosen_shape.height,5)
                return
            if pending:
                # If the incoming whole word cannot fit, prefer a legitimate
                # expansion of the last word over arbitrary whitespace. Keep
                # its origin and never cross the actual obstacle boundary.
                if adaptive and not trailing_frames:
                    previous,old,old_y=pending[-1]
                    if previous['id'] not in variants:
                        choices=[(cost,candidate.height-old.height,code,candidate)
                                 for cost,code,candidate in alternatives(previous)
                                 if candidate.height>old.height+gap-1e-8 and legal_at(candidate,previous,old_y)]
                        if choices:
                            _,_,code,candidate=min(choices,key=lambda v:v[:3])
                            pending[-1]=(previous,candidate,old_y)
                            variants[previous['id']]=list(code)
                advance_lane(overflow=True)
            else:
                # A genuinely unavailable complete column: scan the next one.
                advance_lane()
            if cached and (skipped := reuse_run(index_in_stream)):
                return skipped

    def measure(item):
        if building is None:
            return measure_uncached(item)
        # Compact flow needs only outer dimensions and silhouettes. Keep the
        # child's editable contents in its own projection, never in a lane.
        key = ('frame', item['id'])
        prior = cached.get(key)
        if prior and prior[0] == item:
            building[key] = prior
            return prior[1]
        frames = [(w, h, profile, None) for w, h, profile, _ in measure_uncached(item)]
        building[key] = (item, frames)
        return frames

    def measure_uncached(item):
        kind = item['type']
        if kind in ('clipart','image'):
            limit=doc.get('_register_width_limit_mm') if register_projection and item.get('fixed_size') else None
            maximum=(capacity*width if capacity is not None else
                     limit-margins['left']-margins['right'] if limit is not None else float('inf'))
            iw,ih=_artwork_dimensions(item,usable_height,maximum)
            return [(iw,ih,{'mask':asset_mask(item)},None)]
        if kind=='register':
            geometry=typeset_register(item,metrics)
            iw,ih=geometry['width'],geometry['height']
            if ih>usable_height+1e-8:
                raise DocumentError('Register exceeds its parent writing height')
            return [(iw,ih,{'mask':solid_object_mask()},geometry)]
        if kind=='cartouche':
            try:
                geometry = typeset_cartouche(item,width,
                    capacity*width if capacity is not None else max(width*48,1000),
                    usable_height,metrics,doc['direction'])
            except CartoucheError as error:
                raise DocumentError(str(error)) from error
            iw,ih = geometry['width_mm'],geometry['height']
            mask = cartouche_object_mask(iw,ih,geometry['orientation'],
                                         geometry['terminal_end'],geometry['stroke_mm'])
            return [(iw,ih,{'mask':mask},geometry)]
        if kind=='table':
            try:
                geo = typeset_table(item,width,capacity*width if capacity is not None else None,
                                    None,metrics,doc['direction'])
                fragments = paginate_table(geo,usable_height)
                if register_projection and len(fragments)>1:
                    raise TableError('Table cannot split across a local register; enlarge the register or reduce the table')
            except TableError as error:
                raise DocumentError(str(error)) from error
            return [(frag['width_mm'],frag['height'],
                     {'mask':solid_object_mask()},frag) for frag in fragments]
        raise DocumentError('Unsupported object: '+kind)

    def measure_composition(root):
        """Place a relationship tree in physical local coordinates.

        The root is the independent stream anchor. Each source's upper-left
        point is relative to its direct owner's actual measured bounds.
        All members are editable canonical objects, not a rasterized group.
        """
        members, ink = [], []
        caption_directions = {}
        pending_members = [(root,0.0,0.0,None)]
        cursor = 0
        while cursor < len(pending_members):
            item,x,y,parent = pending_members[cursor]
            cursor += 1
            kind = item['type']
            if kind == 'word':
                quad=quadrat_for(item)
                iw,ih=quad.width,quad.height
                # A caption follows the local writing direction; individual
                # glyphs are reserved rather than the full caption rectangle.
                direction=caption_directions.get(parent,doc['direction'])
                placement={'type':'word','id':item['id'],'signs':item['signs'],
                    'color':word_ink_color(item),'bold':item.get('bold',False),
                    **({'heading':item['heading']} if 'heading' in item else {}),
                    'direction':direction,'quadrat':_quadrat_object_payload(item,quad)}
                for glyph in quad.signs:
                    gx=iw-glyph.x-glyph.width if direction=='rtl' else glyph.x
                    ink.append({'x':x+gx,'y':y+glyph.y,'width':glyph.width,'height':glyph.height,
                                'word_id':item['id']})
            else:
                fragments=measure(item)
                if len(fragments)!=1:
                    raise DocumentError('A composition member cannot be fragmented')
                iw,ih,profile,geometry=fragments[0]
                placement={'id':item['id'],'type':kind}
                part={'x':x,'y':y,'width':iw,'height':ih,'mask':profile.get('mask')}
                if kind in ('clipart','image'):
                    # Resolve relative facing once, using the scope's direction.
                    # Never reflect the anchor positions along with image pixels.
                    face=_physical_auto_flip(item,0,0,doc['direction'],True)
                    placement.update(artwork_id=item.get('artwork_id'),flip=item['flip'],resolved_flip=face)
                    caption_directions[item['id']]=_linked_word_direction(item,face,doc['direction'])
                    part.update(artwork_id=item.get('artwork_id'),flip=face,artwork_body=True)
                else:
                    placement[kind]=geometry
                ink.append(part)
            placement.update(x=x,y=y,width_mm=iw,height=ih,composition_root_id=root['id'])
            if parent is not None:
                placement['linked_to']=parent
            members.append(placement)
            for relation in children.get(item['id'],()):
                anchor=relation['anchor']
                pending_members.append((objects[relation['source_id']],x+anchor['x']*iw,
                                        y+anchor['y']*ih,item['id']))
        conflict=linked_text_conflict(ink,width)
        if conflict:
            for placement in members:
                if placement['id'] in (*conflict,root['id']):
                    placement['linked_text_conflict']=True
        left=min(p['x'] for p in members)
        upper=min(p['y'] for p in members)
        iw=max(p['x']+p['width_mm'] for p in members)-left
        ih=max(p['y']+p['height'] for p in members)-upper
        if ih>usable_height+1e-8:
            raise DocumentError('Linked composition exceeds its local writing height; adjust member dimensions or anchors')
        for part in ink:
            part['x']-=left
            part['y']-=upper
        for placement in members:
            placement['x']-=left
            placement['y']-=upper
        return [(iw,ih,{'mask':union_object_mask(iw,ih,ink)},members)]

    def place_object(item):
        """Place one obstacle without consuming a single reading column.

        The object is anchored at/after the current reading slot. Its visible
        silhouette, never an enclosing group of reserved columns, restricts
        subsequent quadrat origins. Already placed glyphs constrain the anchor.
        """
        nonlocal slot,lane_cursor,lane_start,needs_protected_reflow
        if reserved_objects is not None and item['id'] in reserved_objects['seeds']:
            # Reinsert the exact zero-span object seed at its logical stream
            # event. Offset is relative to the *new* text cursor; its absolute
            # reading-axis anchor remains the one chosen in the first pass.
            for absolute,seed in reserved_objects['seeds'][item['id']]:
                columns.append({**seed,'slot_offset':absolute-slot})
                stats['computed_columns']+=1
            return
        composite=item['id'] in children
        vertical=(not composite and item['type']=='cartouche'
                  and item['orientation']=='vertical')
        inline=(vertical and not item.get('x_offset_mm') and not item.get('y_align')
                and not item.get('stage'))
        fragments=measure_composition(item) if composite else measure(item)
        art_id=None if composite else item.get('artwork_id')
        for fragment_index,(iw,ih,profile,geometry) in enumerate(fragments):
            page_break=bool(fragment_index)
            if fragment_index:
                # A table continuation starts on a genuinely new page.
                finish_lane()
                if capacity is not None and slot<capacity:
                    columns.append({'placements':[],'kind':'words','span':capacity-slot,
                                    'text_top':top,'text_bottom':top})
                clear_page()
                lane_start=top
                lane_cursor=top

            wanted_y=top+(usable_height-ih)*(item.get('y_align',.5)
                                               if len(fragments)==1 else 0.)
            # A fixed-size graphical owner keeps its own placement reference;
            # the envelope of newly attached captions must not recenter it.
            fixed_owner=composite and item.get('fixed_size') and item['type'] in ('clipart','image')
            owner_geometry=geometry[0] if fixed_owner else None
            if fixed_owner:
                owner_y=top+(usable_height-owner_geometry['height'])*item.get('y_align',.5)
                wanted_y=max(top,min(bottom-ih,owner_y-owner_geometry['y']))
            stage=item.get('stage')
            if stage and stage['alignment']!='free':
                if not papyrus:
                    raise DocumentError('Stage alignment requires a papyrus scope')
                root_geometry=geometry[0] if composite else {'y':0.0,'height':ih}
                wanted_y=aligned_top(stage,anchor_offset=root_geometry['y'],
                    anchor_height=root_geometry['height'],group_height=ih,top=top,bottom=bottom,
                    unit=document_grid(doc).unit_mm)
            requested=float(item.get('x_offset_mm',0.)) if len(fragments)==1 else 0.
            if vertical:
                # Keep the resolved center identical for collision checks and
                # both physical projections, including a manual drag.
                shift=round(requested/width)
                if capacity is not None:
                    shift=min(shift,capacity-1)
                requested=shift*width+(width-iw)/2
            if requested>0 and capacity is not None:
                requested=min(requested,max(0.,capacity*width-iw))
            span=max(1,ceil((iw+max(0.,requested)-1e-8)/width))
            owner_delta=None
            if fixed_owner:
                root_width=owner_geometry['width_mm']
                owner_span=max(1,ceil((root_width+max(0.,requested)-1e-8)/width))
                band=owner_span*width-root_width
                align=item.get('x_align',.5)
                lead=(-abs(requested) if requested<0 else
                      min(requested,max(0.,band)) if requested>0 else
                      band*((1-align) if doc['direction']=='rtl' else align))
                offset=(owner_geometry['x'] if doc['direction']=='ltr'
                        else iw-owner_geometry['x']-root_width)
                owner_delta=lead-offset
                span=max(1,ceil((iw+max(0.,owner_delta)-1e-8)/width))
            if capacity is not None and span>capacity:
                raise DocumentError('Object exceeds the selected writing width')

            def choose_anchor():
                # Skip only ANCHOR CANDIDATES, not readable text columns.
                # Moving an object in x does not force word flow to skip x.
                free_band=span*width-iw
                align=item.get('x_align',0. if item['type'] in ('table','cartouche','register') else .5)
                delta=(-abs(requested) if requested<0
                       else min(requested,max(0.,free_band)) if requested>0
                       else free_band*((1-align) if doc['direction']=='rtl' else align))
                if owner_delta is not None:
                    delta=owner_delta
                clearance=gap
                if inline:
                    stop=slot+1
                elif capacity is not None:
                    stop=capacity-span+1
                else:
                    # An earlier float can extend far beyond the writing lane.
                    # Try every nearer slot first, including gaps in the artwork,
                    # then include a candidate beyond all ink even with a
                    # negative shift from a linked owner or a manual offset.
                    occupied_end=max((px+pw for _,_,pw,_,px,_,_ in obstacles),
                                     default=0.)
                    occupied_end=max(occupied_end,(slot+1)*width)
                    stop=max(slot,ceil((occupied_end+clearance-delta)/width))+2
                pending_ink=[(slot*width+glyph.x, _y+glyph.y,
                              glyph.width,glyph.height)
                             for _,quadr,_y in pending for glyph in quadr.signs]
                for candidate in range(slot,stop):
                    x=candidate*width+delta
                    if x < -1e-7 or (capacity is not None and x+iw>capacity*width+1e-7):
                        continue
                    # The helper selects candidate slots only. The following
                    # free_sectors call still checks every actual ink rectangle.
                    preceding=_anchor_word_ink(word_ink_by_slot,x,iw,clearance,width)
                    preceding.extend(pending_ink)
                    facing=(_logical_auto_flip(item,x,iw,page_width,margins,
                                               doc['direction'],papyrus)
                            if not composite and item['type'] in ('clipart','image') else
                            ('mirror' if doc['direction']=='rtl' else 'normal'))
                    if not composite and doc['direction']=='rtl' and item['type'] in ('clipart','image'):
                        facing='normal' if facing=='mirror' else 'mirror'
                    new=(art_id,profile.get('mask'),
                         iw,ih,x,facing,wanted_y)
                    clashes_word=any(not any(a<=y+1e-6 and b>=y+h-1e-6
                        for a,b in free_sectors(art_id,
                            mask=profile.get('mask'),
                            image_width=iw,image_height=ih,x_offset=x,
                            slot_left=px,slot_right=px+pw,top=y,bottom=y+h,
                            clearance=clearance,flip=facing,image_top=wanted_y))
                        for px,y,pw,h in preceding if px<x+iw+clearance and px+pw>x-clearance)
                    if clashes_word and (inline or not priority):continue
                    if any(silhouettes_collide(
                            {'x':px,'y':py,'width':pw,'height':ph,'mask':mask,
                             'flip':flip,'artwork_id':aid},
                            {'x':x,'y':wanted_y,'width':iw,'height':ih,
                             'mask':profile.get('mask'),'flip':facing,
                             'artwork_id':art_id},
                            clearance)
                            for aid,mask,pw,ph,px,flip,py in obstacles
                            if px+pw+clearance>x and x+iw+clearance>px):
                        continue
                    return candidate,x,new,clashes_word
                return None

            if inline:
                # Reading order continues below the frame, or wraps it whole.
                if ih>usable_height+1e-7:
                    raise DocumentError('Cartouche exceeds writing height')
                while True:
                    wanted_y=lane_cursor+gap if lane_cursor>top else top
                    if wanted_y+ih<=bottom+1e-7:
                        placement_plan=choose_anchor()
                        if placement_plan is not None:
                            break
                    advance_lane(overflow=True)
                lane_cursor=wanted_y+ih
            else:
                placement_plan=choose_anchor()
            if placement_plan is None and capacity is not None:
                page_break=True
                # The image cannot legally fit on this page. Only in this
                # genuine overflow case is the remaining page terminated.
                finish_lane()
                if slot<capacity:
                    columns.append({'placements':[],'kind':'words','span':capacity-slot,
                                    'text_top':top,'text_bottom':top})
                clear_page()
                lane_start=top
                lane_cursor=top
                placement_plan=choose_anchor()
            if placement_plan is None:
                raise DocumentError('Object has no collision-free anchor')
            anchor,x,new_obstacle,clashes_word=placement_plan
            if priority and clashes_word:
                needs_protected_reflow=True
            if composite:
                placement=None  # full member geometry is retained in this small linked column
            elif compact:
                placement=(item['id'],round(wanted_y,5),round(ih,5),round(iw,5))
            else:
                placement={'id':item['id'],'type':item['type'],
                           'y':round(wanted_y,5),'height':round(ih,5),
                           'width_mm':round(iw,5)}
                if item['type'] in ('clipart','image'):
                    px=(margins['left']+x if doc['direction']=='ltr'
                        else page_width-margins['right']-x-iw if not papyrus else x)
                    placement.update(artwork_id=item.get('artwork_id'),flip=item['flip'],
                        resolved_flip=_physical_auto_flip(item,px,page_width,
                                                           doc['direction'],papyrus))
                else:placement[item['type']]=geometry
            if composite or item['type'] in ('table','cartouche','register'):
                nested_masks[item['id']]=profile['mask']
            # span=0 is intentional: an obstacle is painted on top of the
            # available-space map, never inserted as N empty text columns.
            seed={'placements':[placement],'text_top':round(wanted_y,5),
                  'text_bottom':round(wanted_y+ih,5),'span':0,
                  'slot_offset':anchor-slot,'slot_width':span,
                  'kind':'clipart' if item['type'] in ('clipart','image') else item['type'],
                  'float_offset':requested}
            if composite:
                seed.update(kind='composition',placements=geometry,
                            composition_root_id=item['id'],composition_width=iw)
                if owner_delta is not None:
                    seed['composition_logical_delta']=owner_delta
            if page_break:seed['break_before']=True
            if fragment_index:
                seed['table_fragment_index']=fragment_index
            elif item['type']=='table':seed['table_fragment_index']=0
            columns.append(seed)
            if priority and not inline:
                reserved.setdefault(item['id'],[]).append((anchor,seed))
                reserved_obstacles.append(new_obstacle)
            stats['computed_columns']+=1
            if inline:
                trailing_frames.append((seed, len(obstacles)))
            obstacles.append(new_obstacle)
            reset_origins()
            # Keep pending quadrats, current slot and their natural y cursor.
            # Their column can continue once the object occupies its contour.

    index_in_stream = start_index
    while index_in_stream < len(stream):
        item = stream[index_in_stream]
        if item['id'] in linked_sources:
            index_in_stream += 1
            continue
        if item['type']=='word':
            if cached and not pending and lane_cursor == top and not trailing_frames:
                skipped = reuse_run(index_in_stream)
                if skipped:
                    index_in_stream += skipped
                    continue
            index_in_stream += insert_word(item) or 1
        else:
            run_start = None
            place_object(item)
            index_in_stream += 1
    finish_lane()
    if priority and needs_protected_reflow:
        # Multi-fragment tables currently use page-continuation mechanics;
        # do not freeze their overlapping local slot counters. Keep their
        # established layout until continuation anchors are unified.
        if any(len(seeds)>1 for seeds in reserved.values()):
            return _layout(doc,metrics,None,compact,register_projection=register_projection,
                           protect_objects=False, validated=True)
        result, final_stats = _layout(doc,metrics,None,compact,
            register_projection=register_projection,protect_objects=False,
            lane_cache=lane_cache, validated=True,
            reserved_objects={'seeds':reserved,'masks':nested_masks,'obstacles':reserved_obstacles})
        final_stats['mode']='protected_object_reflow'
        if lane_cache is not None:
            final_stats['anchor_pass_computed_columns'] = stats['computed_columns']
        return result, final_stats
    pages = _pack_pages(doc,columns,width,page_width,page_height,capacity,compact,nested_masks)
    # The same column records are used by editing, compact rendering and print.
    for page in pages:
        for column in page['columns']:
            if column['kind']!='words' or not flow_links:
                continue
            links = {}
            for p in column['placements']:
                ident = p[0] if compact else p['id']
                if ident in flow_links:
                    links[ident] = flow_links[ident]
                    if not compact:
                        p['linked_to'] = flow_links[ident]
            if links:
                column['flow_links'] = links
    result = {'document_id':doc['id'],'revision':doc['revision'],
              'font_size_pt':doc['font_size_pt'],'direction':doc['direction'],
              'column_width_mm':width,'surface':surface,
              'margins_mm':margins,'pages':pages,'warnings':warnings,
              'relations':deepcopy(relations)}
    return result,stats


def typeset_register(item: dict, glyph_metrics: dict | None = None) -> dict:
    """Cache independent local geometry, never a parent's physical position.

    Small immutable content keys prevent an unchanged register from being
    typeset again when surrounding text grows. Large fields bypass the cache
    rather than retaining unbounded copies of their source and projection.
    """
    if len(item['items'])>512:
        return _typeset_register(item,glyph_metrics)
    # The parent placement fields have no effect on the local document.
    local={k:v for k,v in item.items() if k not in ('x_align','y_align','x_offset_mm')}
    key=json.dumps(local,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    if len(key)>65536:
        return _typeset_register(item,glyph_metrics)
    metrics_key=json.dumps(glyph_metrics or {},sort_keys=True,separators=(',',':'))
    if len(metrics_key)>262144:
        return _typeset_register(item,glyph_metrics)
    return deepcopy(_register_geometry_cached(key,metrics_key))


@lru_cache(maxsize=16)
def _register_geometry_cached(content,metrics):
    return _typeset_register(json.loads(content),json.loads(metrics))


def _typeset_register(item: dict, glyph_metrics: dict | None = None) -> dict:
    """Reuse the sole compositor inside a local grid, not a second text engine.

    A fixed-width register rejects a composition that exceeds its rectangle.
    Older expandable fields retain their minimum-width semantics. Children
    use local coordinates; root text treats the field as a protected rectangle.
    """
    child=register_document(item)
    layout,_=_layout(child,glyph_metrics,None,register_projection=True)
    page=layout['pages'][0]
    if item.get('fixed_width') and page['width'] > item['width_mm']+1e-7:
        raise DocumentError('Register content exceeds its fixed width; resize the register or reduce its contents')
    requested=item['width_mm'] if item.get('fixed_width') else max(page['width'],item['width_mm'])
    delta=requested-page['width'] if item['direction']=='rtl' else 0
    if delta:
        for column in page['columns']:
            column['x']+=delta
            if 'composition_x' in column: column['composition_x']+=delta
            for placement in column['placements']:
                placement['x']+=delta
        for line in page['dividers']:
            line['x']+=delta
    page['width']=requested
    page['direction']=item['direction']
    page['border']=item['border']
    page['relations']=layout['relations']
    return page

def layout_document(doc: dict, glyph_metrics: dict | None = None) -> dict:
    """Full deterministic layout, also used as the parity oracle for tests."""
    return _layout(doc, glyph_metrics, None)[0]
