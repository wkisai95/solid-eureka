"""The sAERO allocator: what every Aero pool should pay its voters in the next 47 hours, and how to split a position.

store.py     hour by hour, what each pool earned for its voters and the votes it had (the only input of the model)
season.py    how fees move with the hour, the weekend and the days the US stock market is closed
model.py     the forecast: two averages of a pool's pay, compared with the market's, the check of its last hour, and
             a line fitted on the past
allocate.py  the split of a position that earns most, within the user's limits (the page has the same code in JS)
track.py     every run writes down a forecast, and checks all of them until their 47 hours are over
learn.py     the results of the trials bend the forecast towards what would have earned more
when.py      how a split earns as it grows old, and whether any hour of the day is a better one to redo it
stays.py     what every position earned in each pool it has voted, over the last five weeks, and the rankings
radar.py     what the previous radar worked its estimate out from, for the option «Calcola sull'APR»
run.py       one run: reads what the monitor collected, writes alloc.json for the page
"""

HOUR = 3600
DAY = 24 * HOUR
W = 47                  # hours a position is locked after an allocation: what every forecast is about
SOON = 12               # hours of the first of the checks the page shows by day (track.py)
