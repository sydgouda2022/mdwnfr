"""Preflight linked geometry, place captions and apply reversible Adjust operations."""
from __future__ import annotations

from copy import deepcopy

from .document import (
    SURFACES,
    DocumentError,
    asset_mask,
    register_document,
    validated_margins,
)
from .layout_flow import (
    _layout,
    typeset_register,
)
from .layout_geometry import (
    LAYOUT_PARAMETERS,
    _artwork_dimensions,
    _artwork_frame,
    artwork_ink_conflict,
)
from .quadrat import (
    gap_for_column,
)
from .stage import stage_active


def validate_linked_geometry(before: dict | None, after: dict, *,
                             register_projection: bool = False) -> None:
    """Reject an unplaceable changed relationship scope before committing it.

    Reuse the authoritative compositor on the affected linked members only.
    An ordinary text edit outside the relationship graph does not recompose
    the linked groups here; unrelated text remains the layout worker's job.
    """
    relations=[r for r in after.get('relations') or [] if not r.get('pending')]
    prior=before or {}
    fixed_art=[obj for obj in after['items'] if obj['type'] in ('clipart','image') and obj.get('fixed_size')]
    if fixed_art:
        height,width=_artwork_frame(after,register_projection)
        for obj in fixed_art:
            _artwork_dimensions(obj,height,width)
    old_containers={o['id']:o for o in prior.get('items',[]) if o['type'] in ('table','cartouche')}
    changed_frame=any(after.get(k)!=prior.get(k) for k in LAYOUT_PARAMETERS if k!='relations')
    for item in after['items']:
        if item['type'] in ('table','cartouche') and (changed_frame or item!=old_containers.get(item['id'])):
            _layout({**after,'items':[item],'relations':[]},None,None,
                    register_projection=register_projection)
    endpoints={r[k] for r in relations for k in ('source_id','target_id')}
    endpoints.update(obj['id'] for obj in after['items'] if stage_active(obj))
    if endpoints:
        relevant=[obj for obj in after['items'] if obj['id'] in endpoints]
        previous=[obj for obj in prior.get('items',[]) if obj['id'] in endpoints]
        if (relations != prior.get('relations') or relevant != previous
                or any(after.get(k)!=prior.get(k) for k in LAYOUT_PARAMETERS)):
            # Pending links are deliberately outside this reduced geometry
            # scope. The complete document was structurally validated before
            # preflight; retaining deferred edges here creates dangling IDs.
            candidate={**after,'items':relevant,'relations':relations}
            _layout(candidate,None,None,register_projection=register_projection)
    # Changed register streams own separate geometry; inspect only altered
    # branches. A relationship nested two or more levels is equally protected.
    previous_registers={obj['id']:obj for obj in prior.get('items',[])
                        if obj['type']=='register'}
    for obj in after['items']:
        if obj['type']!='register':
            continue
        old=previous_registers.get(obj['id'])
        if obj!=old:
            # A bounded field must fit before the edit/history/import commits,
            # including when a nested edit changes the extent of its parent.
            if obj.get('fixed_width') or any(child['type'] in ('table','cartouche') for child in obj['items']):
                typeset_register(obj)
            validate_linked_geometry(register_document(old) if old is not None else None,
                                     register_document(obj),register_projection=True)


def _register_width_limit(doc: dict, register_projection: bool) -> float | None:
    """Only a derived local register projection carries this author constraint."""
    return doc.get('_register_width_limit_mm') if register_projection else None


def _fits_register_width(layout: dict, limit: float | None) -> bool:
    return limit is None or all(p['width'] <= limit+1e-7 for p in layout['pages'])


def resolve_linked_text(doc: dict, selected_id: str, *, register_projection: bool = False,
                        preserve_ids: frozenset[str] | None = None) -> list:
    """Repair one selected relationship tree; return only revised relations.

    The same compositor measures every word and graphical owner. During
    activation, already active captions are immutable and are accepted first.
    Remaining words use stream order, preferring a downward exit from another
    word of the same caption when activating new links. Existing conflict
    repair otherwise keeps the earlier-word priority and nearest-axis search.
    The bounded search backtracks within a tree, preserving shared-anchor
    caption order. It is not a global optimizer.
    Failure is atomic; the caller commits only after canonical validation.
    """
    activation=preserve_ids is not None
    preserve_ids=preserve_ids or frozenset()
    all_relations=doc.get('relations') or []
    relations=[r for r in all_relations if not r.get('pending') and not r.get('flow')]
    parents={r['source_id']:r for r in relations}
    children={}
    for relation in relations:
        children.setdefault(relation['target_id'],[]).append(relation['source_id'])
    root=selected_id
    while root in parents:
        root=parents[root]['target_id']
    if root not in children:
        raise DocumentError('Select a linked composition first')
    ids={root}
    pending=[root]
    while pending:
        for child in children.get(pending.pop(),()):
            ids.add(child)
            pending.append(child)
    scoped={**doc,'items':[i for i in doc['items'] if i['id'] in ids],
            'relations':[r for r in relations if r['source_id'] in ids]}
    initial=_layout(scoped,None,None,register_projection=register_projection)[0]
    pos={p['id']:p for page in initial['pages'] for col in page['columns'] for p in col['placements']}
    width=initial['column_width_mm']
    gap=gap_for_column(width)
    labels=[i for i in scoped['items'] if i['type']=='word']
    def rects(ident):
        p=pos[ident]
        rtl=p.get('direction',doc['direction'])=='rtl'
        return [(p['x']+(p['width_mm']-g['x']-g['width'] if rtl else g['x']),
                 p['y']+g['y'],g['width'],g['height']) for g in p['quadrat']['signs']]
    source_by_id={item['id']:item for item in scoped['items']}
    artworks=[{'x':p['x'],'y':p['y'],'width':p['width_mm'],'height':p['height'],
              'mask':asset_mask(source_by_id[p['id']]),'artwork_id':p.get('artwork_id'),
              'flip':p['resolved_flip']} for p in pos.values() if p['type'] in ('clipart','image')]
    # Valid authored captions stay fixed. A legacy caption violating the new
    # body protection must be repairable, not permanently frozen.
    preserve_ids=frozenset(i for i in preserve_ids if i in pos and
        not artwork_ink_conflict(rects(i),artworks,gap))
    labels.sort(key=lambda item:item['id'] not in preserve_ids)
    def bounds(rectangles):
        return (min(x for x,y,w,h in rectangles),min(y for x,y,w,h in rectangles),
                max(x+w for x,y,w,h in rectangles),max(y+h for x,y,w,h in rectangles))
    def collides(a,b):
        return any(min(x+w,X+W)-max(x,X)>1e-8 and min(y+h,Y+H)-max(y,Y)>1e-8
                   for x,y,w,h in a for X,Y,W,H in b)
    def intersects(a,b):
        return min(a[2],b[2])-max(a[0],b[0])>1e-8 and min(a[3],b[3])-max(a[1],b[1])>1e-8
    accepted=[]
    accepted_ids=[]
    changed={}
    limit=_register_width_limit(doc,register_projection)
    trials=0
    attempts=0
    graph_bounds=[(p['x'],p['y'],p['x']+p['width_mm'],p['y']+p['height'])
                  for p in pos.values() if p['type']!='word']
    label_ids={label['id'] for label in labels}
    margins=validated_margins(doc)
    height=doc['papyrus_height_mm'] if doc['surface']=='papyrus' else SURFACES[doc['surface']][1]
    usable_height=height-margins['top']-margins['bottom']
    usable_width=None if limit is None else limit-margins['left']-margins['right']

    def fits_trial(ident=None, anchor=None):
        """Validate a partial or complete solution using the canonical compositor."""
        nonlocal trials
        if limit is None and ident is not None:
            return True
        if trials>=max(256,len(labels)*16+1):
            raise DocumentError('Register adjustment reached its bounded search limit')
        trials+=1
        omit=label_ids-set(accepted_ids)-({ident} if ident else set())
        anchors={**changed,**({ident:anchor} if ident else {})}
        trial={**doc,'items':[i for i in doc['items'] if i['id'] not in omit],
               'relations':[{**r,'anchor':anchors[r['source_id']]} if r['source_id'] in anchors else r
                            for r in all_relations if r['source_id'] not in omit and r['target_id'] not in omit]}
        try:
            projection=_layout(trial,None,None,register_projection=register_projection)[0]
        except DocumentError:
            return False
        if not _fits_register_width(projection,limit):
            return False
        return ident is not None or not any(
            p['id']==root and p.get('linked_text_conflict')
            for page in projection['pages'] for col in page['columns'] for p in col['placements'])

    def full_rect(ident,dx=0.,dy=0.):
        p=pos[ident]
        return (p['x']+dx,p['y']+dy,p['x']+dx+p['width_mm'],p['y']+dy+p['height'])

    def range_key(ident):
        r=parents[ident]
        return (r['target_id'],r['anchor']['x'],r['anchor']['y'])

    def previous_in_range(ident):
        if not activation or ident in preserve_ids:
            return None
        return next((entry[2] for other,entry in reversed(list(zip(accepted_ids,accepted)))
                     if other not in preserve_ids and range_key(other)==range_key(ident)),None)

    def ordered(box,previous,rtl):
        if previous is None:
            return True
        left,top,right,bottom=box
        pl,pt,pr,pb=previous
        # Right-aligned RTL columns and left-aligned LTR columns. The next
        # column may start at the top, but cannot move against reading order.
        same=abs((right-pr) if rtl else (left-pl))<=1e-4
        forward=right<=pl+1e-4 if rtl else left>=pr-1e-4
        return (same and top>=pb-1e-4) or forward

    def options(index):
        nonlocal attempts
        ident=labels[index]['id']
        ink=rects(ident)
        envelope=bounds(ink)
        relation=parents[ident]
        owner=pos[relation['target_id']]
        anchor=relation['anchor']
        p=pos[ident]
        rtl=p.get('direction',doc['direction'])=='rtl'
        previous=previous_in_range(ident)
        overlap=any(intersects(envelope,b) and collides(ink,other) for other,b,_ in accepted)
        if ident in preserve_ids and overlap:
            raise DocumentError('Existing linked captions conflict; resolve their overlap before activating new links')

        candidates={(0.,0.)}
        if ident not in preserve_ids:
            for _,b,_ in accepted:
                candidates.update(((b[0]-envelope[2]-gap,0.),
                                   (b[2]-envelope[0]+gap,0.),
                                   (0.,b[1]-envelope[3]-gap),
                                   (0.,b[3]-envelope[1]+gap)))
            # Candidate exits around each actual body, not just other words.
            for art in artworks:
                ax,ay,aw,ah=(art[k] for k in ('x','y','width','height'))
                candidates.update(((ax-envelope[2]-gap,0.),(ax+aw-envelope[0]+gap,0.),
                                   (0.,ay-envelope[3]-gap),(0.,ay+ah-envelope[1]+gap)))
                candidates.update(((ax-p['width_mm']-gap-p['x'],0.),
                                   (ax+aw+gap-p['x'],0.),
                                   (0.,ay-p['height']-gap-p['y']),
                                   (0.,ay+ah+gap-p['y'])))
            placed=graph_bounds+[r for _,_,r in accepted]
            left=min(b[0] for b in placed)
            right=max(b[2] for b in placed)
            upper=min(b[1] for b in placed)
            lower=max(b[3] for b in placed)
            if usable_width is not None:
                xs={left-p['x'],right-p['width_mm']-p['x'],
                    right-usable_width-p['x'],left+usable_width-p['width_mm']-p['x']}
                ys={0.,*(dy for dx,dy in candidates if dx==0.)}
                candidates.update((dx,dy) for dx in xs for dy in ys)
            # Height exits also work when the initial position has no ink
            # collision; consider the full word rectangle, not just its ink.
            candidates.update(((0.,upper-p['y']),
                               (0.,lower-p['height']-p['y']),
                               (0.,upper+usable_height-p['height']-p['y']),
                               (0.,lower-usable_height-p['y'])))
            if previous is not None:
                pl,pt,pr,pb=previous
                align=(pr-p['width_mm'] if rtl else pl)-p['x']
                advance=(pl-p['width_mm']-gap if rtl else pr+gap)-p['x']
                start=min(p['y'],pt,*(r[1] for other,(_,_,r) in zip(accepted_ids,accepted)
                                        if range_key(other)==range_key(ident) and other not in preserve_ids))
                candidates.update(((align,pb+gap-p['y']),
                                   (advance,start-p['y']),(advance,0.)))
        same_owner=any(parents[other]['target_id']==relation['target_id'] for other in accepted_ids)

        def priority(d):
            dx,dy=d
            if abs(dx)+abs(dy)<1e-10:
                return (0,0.,False,0.,0.)
            rect=full_rect(ident,dx,dy)
            aligned=previous is not None and abs(
                (rect[2]-previous[2]) if rtl else (rect[0]-previous[0]))<=1e-4
            downward=activation and (aligned or (same_owner and dx==0 and dy>0))
            return (1 if downward else 2,abs(dx)+abs(dy),bool(dx),dx,dy)

        seen=set()
        for dx,dy in sorted(candidates,key=priority):
            attempts+=1
            if attempts>max(4096,len(labels)*512):
                raise DocumentError('Linked-text adjustment reached its bounded search limit')
            ax=round(anchor['x']+dx/owner['width_mm'],8)
            ay=round(anchor['y']+dy/owner['height'],8)
            if (ax,ay) in seen:
                continue
            seen.add((ax,ay))
            # Do not round a previously authored anchor when leaving it alone.
            proposed=anchor if dx==0. and dy==0. else {'x':ax,'y':ay}
            dx=(proposed['x']-anchor['x'])*owner['width_mm']
            dy=(proposed['y']-anchor['y'])*owner['height']
            shifted=[(x+dx,y+dy,w,h) for x,y,w,h in ink]
            box=bounds(shifted)
            rect=full_rect(ident,dx,dy)
            if not ordered(rect,previous,rtl):
                continue
            if any(intersects(box,b) and collides(shifted,other) for other,b,_ in accepted):
                continue
            if artwork_ink_conflict(shifted,artworks,gap):
                continue
            combined=graph_bounds+[r for _,_,r in accepted]+[rect]
            if max(b[3] for b in combined)-min(b[1] for b in combined)>usable_height+1e-7:
                continue
            if usable_width is not None and max(b[2] for b in combined)-min(b[0] for b in combined)>usable_width+1e-7:
                continue
            if not fits_trial(ident,proposed):
                continue
            yield ident, proposed, anchor, (shifted,box,rect)

    # Iterative search: no implicit Python recursion/word-count limit.
    # Search effort scales with input size, not a fixed caption size.
    stack=[]
    solved=False
    while True:
        depth=len(accepted_ids)
        if depth==len(labels):
            if fits_trial():
                solved=True
                break
            if not accepted_ids:
                break
            ident=accepted_ids.pop();accepted.pop();changed.pop(ident,None)
            continue
        if len(stack)==depth:
            stack.append(iter(options(depth)))
        try:
            ident,proposed,original,entry=next(stack[depth])
        except StopIteration:
            stack.pop()
            if not accepted_ids:
                break
            ident=accepted_ids.pop();accepted.pop();changed.pop(ident,None)
            continue
        if proposed!=original:
            changed[ident]=proposed
        accepted.append(entry)
        accepted_ids.append(ident)
    if not solved:
        raise DocumentError('No legal automatic linked-text adjustment; move or resize the composition manually')
    if not changed:
        if limit is not None and activation:
            return all_relations
        raise DocumentError('No linked text overlaps in the selected composition')
    revised=[{**r,'anchor':changed[r['source_id']]} if r['source_id'] in changed else r for r in all_relations]
    repaired={**scoped,'relations':[r for r in revised if r['source_id'] in ids and not r.get('pending')]}
    verified=_layout(repaired,None,None,register_projection=register_projection)[0]
    if any(p.get('linked_text_conflict') for page in verified['pages'] for c in page['columns'] for p in c['placements']):
        raise DocumentError('Automatic adjustment did not resolve every linked-text overlap')
    return revised


def adjust_pending_links(doc: dict, *, register_projection: bool = False) -> list:
    """Activate deferred text links atomically, then resolve word overlaps.

    This is the first constraint-solving step, not the final historical
    composition solver. A neutral anchor is an initial placement candidate;
    the existing bounded resolver handles overlaps. Never change object sizes.
    """
    relations=doc.get('relations') or []
    pending=[r for r in relations if r.get('pending')]
    if not pending:
        raise DocumentError('No text links awaiting adjustment')
    # Previously active caption anchors are constraints, not new suggestions.
    preserve_ids=frozenset(r['source_id'] for r in relations if not r.get('pending') and not r.get('flow'))
    revised=[{k:v for k,v in r.items() if k!='pending'} if r.get('pending') else deepcopy(r) for r in relations]
    parents={r['source_id']:r['target_id'] for r in revised if not r.get('flow')}
    pending_by_root={}
    for r in pending:
        if r.get('flow'):
            continue
        root=r['target_id']
        while root in parents:
            root=parents[root]
        pending_by_root.setdefault(root,set()).add(r['source_id'])
    # Process independent composition trees in document order, not random
    # UUID order. Unsolved pending words in later trees cannot veto a trial
    # for the current tree: their provisional anchors are not constraints.
    # They remain in the original document until the atomic final commit.
    roots=[item['id'] for item in doc['items'] if item['id'] in pending_by_root]
    remaining={r['source_id'] for r in pending if not r.get('flow')}
    by_source={r['source_id']:r for r in revised}
    for root in roots:
        remaining.difference_update(pending_by_root[root])
        candidate={**doc,
                   'items':[i for i in doc['items'] if i['id'] not in remaining],
                   'relations':[by_source[r['source_id']] for r in revised
                                if r['source_id'] not in remaining]}
        snapshot=_layout(candidate,None,None,register_projection=register_projection)[0]
        if (not _fits_register_width(snapshot,_register_width_limit(candidate,register_projection))
                or any(p['id']==root and p.get('linked_text_conflict')
                       for page in snapshot['pages'] for col in page['columns'] for p in col['placements'])):
            resolved=resolve_linked_text(candidate,root,register_projection=register_projection,
                                         preserve_ids=preserve_ids)
            by_source.update((r['source_id'],r) for r in resolved)
    # Restore the exact original item and relation order and validate the
    # complete scope. No partial solution can escape this transaction.
    candidate={**doc,'relations':[by_source[r['source_id']] for r in revised]}
    verified=_layout(candidate,None,None,register_projection=register_projection)[0]
    if not _fits_register_width(verified,_register_width_limit(candidate,register_projection)):
        raise DocumentError('Linked text cannot fit within the fixed register width')
    if any(p['id'] in roots and p.get('linked_text_conflict')
           for page in verified['pages'] for col in page['columns'] for p in col['placements']):
        raise DocumentError('Linked text cannot be adjusted within the current constraints')
    return candidate['relations']


def adjust_document(doc: dict, *, register_projection: bool = False,
                    flow_ranges: bool = False) -> dict:
    """One bottom-up constraint pass; no mutation of the input document.

    Each register owns its geometry and relation graph. Activate deferred
    links, repair active text conflicts and validate each affected scope
    using the same compositor. Unchanged objects retain their identity.
    Only explicitly scheduled figures can resize. Each child reports its
    own failing scope, even when a sibling was already solved.
    """
    try:
        return _adjust_scope(doc, register_projection, flow_ranges)
    except DocumentError as error:
        scope = doc['id'] if register_projection else 'Document'
        ids = [o['id'] for o in doc['items'] if o['type']=='clipart' and o.get('stage',{}).get('adjust')]
        ids.extend(r['source_id'] for r in doc.get('relations') or [])
        detail = f" ({', '.join(ids[:8])})" if ids else ''
        raise DocumentError(f"{scope}{detail} / {error}") from error


def _adjust_scope(doc, register_projection, flow_ranges):
    from .figures import plan_figures
    items=[]
    for obj in doc['items']:
        if obj['type']=='register':
            child=adjust_document(register_document(obj),register_projection=True,
                                  flow_ranges=flow_ranges)
            if child['items']!=obj['items'] or child['relations']!=obj['relations']:
                obj={**obj,'items':child['items'],'relations':child['relations']}
        items.append(obj)
    candidate={**doc,'items':items}
    plan_figures(candidate)
    relations=doc.get('relations') or []
    if flow_ranges:
        # Adjust converts contiguous legacy multiword ranges, not isolated
        # captions or words explicitly positioned by the author (flow=False).
        by_source={r['source_id']:r for r in relations}
        runs=[]; run=[]; target=None
        for obj in items:
            rel=by_source.get(obj['id'])
            eligible=(obj['type']=='word' and rel is not None
                      and rel.get('flow') is not False)
            key=(rel['target_id'],rel['kind']) if eligible else None
            if key!=target or key is None:
                if len(run)>1:
                    runs.extend(run)
                run=[]
            if eligible:
                run.append(obj['id'])
            target=key
        if len(run)>1:
            runs.extend(run)
        selected=set(runs)
        if selected:
            relations=[{**r,'flow':True} if r['source_id'] in selected else r
                       for r in relations]
            candidate['relations']=relations
    if any(r.get('pending') for r in relations):
        candidate['relations']=adjust_pending_links(candidate,register_projection=register_projection)
    if candidate.get('relations'):
        snapshot=_layout(candidate,None,None,register_projection=register_projection)[0]
        roots=sorted({p['id'] for page in snapshot['pages'] for col in page['columns']
                      for p in col['placements'] if p.get('linked_text_conflict')
                      and p.get('composition_root_id')==p['id']})
        for root in roots:
            candidate['relations']=resolve_linked_text(candidate,root,register_projection=register_projection)
    # Ordinary text-only scopes already have canonical layout. Do not create
    # a revision, run aesthetic redesign or resize objects just to Adjust.
    if candidate['items']!=doc['items'] or candidate.get('relations')!=doc.get('relations'):
        verified=_layout(candidate,None,None,register_projection=register_projection)[0]
        if not _fits_register_width(verified,_register_width_limit(candidate,register_projection)):
            raise DocumentError('Adjusted scene exceeds the level width')
        if any(p.get('linked_text_conflict') for page in verified['pages']
               for col in page['columns'] for p in col['placements']):
            raise DocumentError('Unresolved linked text constraint')
    return candidate
