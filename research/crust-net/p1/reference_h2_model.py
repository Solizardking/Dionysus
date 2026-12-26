"""Independent Python reference for p1/net_h2_account.crust (unbounded ints)."""

U64_MAX = 2**64 - 1


def add_fits(a, b):
    return a + b <= U64_MAX


def h2_confirmed(observed, authorized):
    return observed == 2 and bool(authorized)


def stream_allowed(in_flight, limit):
    return in_flight < limit


def concurrency_respected(peak, limit, has_server, server):
    if peak > limit:
        return False
    if has_server:
        return peak <= server
    return True


def reuse_observed(conns, completed):
    return conns == 1 and completed > 1


def batch_overflows(total, body):
    return total + body > U64_MAX


def batch_add(total, body):
    return min(total + body, U64_MAX)


def batch_within_budget(overflowed, total, budget):
    return (not overflowed) and total <= budget


def admitted_count(requested, max_requests):
    return min(requested, max_requests)


def classify_batch(observed, authorized, admitted, ok, refused, peak, limit,
                   has_server, server, overflowed, total, budget):
    if not (observed == 2 and authorized):
        return 1
    if admitted == 0:
        return 6
    if peak > limit or (has_server and peak > server):
        return 2
    if overflowed or total > budget:
        return 5
    if ok != admitted:
        return 4
    if refused != 0:
        return 3
    return 0
