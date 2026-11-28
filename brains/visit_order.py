"""In what order one Ultima visits its ATMs (shared base).

A trip starts where the Ultima is, visits every ATM it was given, and ends
at its vault. Finding the best order is a small traveling salesman problem.

* Nearest Neighbor builds an order fast: always drive to the closest ATM not
  visited yet.
* 2 opt (Croes, 1958) then improves it: reverse one stretch of the order,
  for example A B C D -> A C B D, and keep the change only if the trip gets
  shorter. Repeat until no reversal helps. It only ever keeps a better
  order, so it can never make a trip longer than Nearest Neighbor's.

"Shorter" means less time, not fewer meters: with the cargo slowdown, the
order of pick ups changes how fast each leg is driven.
"""

# Two trip times closer than this count as equal, so float noise cannot
# make 2 opt swap back and forth.
TIME_EPSILON = 1e-9


def nearest_neighbor(start: int, stops: list, meters) -> list:
    """meters(a, b): driving distance between two spots."""
    order = []
    here = start
    left = sorted(stops)
    while left:
        closest = min(left, key=lambda stop: (meters(here, stop), stop))
        order.append(closest)
        left.remove(closest)
        here = closest
    return order


def reverse_stretch(order: list, first: int, last: int) -> list:
    """The order with positions first..last (both included) reversed."""
    return order[:first] + order[first:last + 1][::-1] + order[last + 1:]


def two_opt(order: list, trip_time) -> tuple[list, int]:
    """Improve an order. Returns the best order found and how many orders were tried.

    trip_time(order): how long the whole trip takes in that order.
    """
    best = list(order)
    best_time = trip_time(best)
    tried = 0
    improved = True
    while improved:
        improved = False
        for first in range(len(best) - 1):
            for last in range(first + 1, len(best)):
                candidate = reverse_stretch(best, first, last)
                tried += 1
                candidate_time = trip_time(candidate)
                if candidate_time < best_time - TIME_EPSILON:
                    best, best_time = candidate, candidate_time
                    improved = True
    return best, tried
