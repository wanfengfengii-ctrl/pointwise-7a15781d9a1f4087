OUTPUT_MIN = -10
OUTPUT_MAX = 10
ROUTES = ('main', 'backup')


class RadioError(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


def require_id(value, field):
    if (not isinstance(value, str) or not value or value != value.strip()
            or not value.isprintable()):
        raise RadioError('invalid_identifier', f'{field} must be a printable identifier')
    return value


def require_id_list(values, field):
    if not isinstance(values, list):
        raise RadioError('invalid_list', f'{field} must be an array')
    return [require_id(value, field) for value in values]


def require_route(route):
    if route not in ROUTES:
        raise RadioError('invalid_route', 'route must be main or backup')
    return route


def validate_block_length(length):
    if type(length) is not int or length < 1:
        raise RadioError('invalid_block_length', 'block length must be a positive integer')
    return length


def validate_integer_samples(samples, length):
    if not isinstance(samples, list) or len(samples) != length:
        raise RadioError('invalid_samples', f'expected an array of {length} samples')
    if any(type(sample) is not int for sample in samples):
        raise RadioError('invalid_samples', 'each sample must be an integer')
    return list(samples)
