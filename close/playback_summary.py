def build_playback_summary(receipts):
    playback = []
    for receipt in receipts:
        playback.append({
            'sequence': receipt['sequence'],
            'seat': receipt['seat'],
            'beat': receipt['beat'],
            'request_id': receipt['request_id'],
            'samples': list(receipt['samples']),
            'origins': [dict(origin) for origin in receipt['origins']],
        })
    return playback
