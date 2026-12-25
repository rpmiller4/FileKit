"""Shared transfer batch boundaries for staging and the read-only console."""
def batches(items,cfg):
    group=[]
    total=0
    for a in items:
        size=sum(x['size'] for x in a['parts'].values())
        if group and (len(group)>=cfg['batchItems'] or size+total>cfg['maxBatchMiB']*1048576):
            yield group
            total=0
            group=[]
        group.append(a)
        total+=size
    if group: yield group
