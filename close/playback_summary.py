def build_playback_summary(receipts):
    playback = []
    for receipt in receipts:
        entry = {
            'sequence': receipt['sequence'],
            'seat': receipt['seat'],
            'beat': receipt['beat'],
            'request_id': receipt['request_id'],
            'samples': list(receipt['samples']),
            'origins': [dict(origin) for origin in receipt['origins']],
        }
        if receipt.get('retake') is not None:
            entry['retake'] = dict(receipt['retake'])
        playback.append(entry)
    return playback
