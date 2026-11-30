"""Opt-in billable, small-corpus test of the unchanged container preparation CLI."""
import argparse
from pathlib import Path
import subprocess
import sys


TEXT = '''Python lists and tuples
A list is an ordered mutable collection. Lists are written using square brackets,
such as colors = ['red', 'blue']. Indexing starts at zero, so colors[0] is 'red'.
The len() function returns the number of items. The append() method adds one item
to the end of a list. The pop() method removes and returns the last item when no
index is supplied. List items can be changed by assigning to an index.
A tuple is an ordered immutable collection. Coordinates such as (3, 4) can be
stored in a tuple. Tuple items cannot be replaced by assignment to an index.
Both lists and tuples support indexing, iteration, and len().

Python dictionaries
A dictionary stores key-value pairs. A dictionary literal uses braces, such as
person = {'name': 'Ada', 'age': 20}. The expression person['name'] returns 'Ada'.
Dictionary keys are unique. Assigning a value to an existing key replaces its
previous value. The expression person['age'] = 21 changes the stored age to 21.
The get() method can return a default for a missing key, such as
person.get('city', 'unknown'). The keys() method provides the dictionary's keys.
The items() method provides key-value pairs. The expression 'name' in person
checks whether the dictionary has the key 'name'.
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-api', action='store_true')
    args = parser.parse_args()
    if not args.allow_api:
        parser.error('Pass --allow-api to authorize billable preparation calls')
    source = Path('/app/data/sources/container_smoke')
    source.joinpath('files').mkdir(parents=True, exist_ok=True)
    source.joinpath('urls.json').write_text('[]')
    source.joinpath('files/basics.txt').write_text(TEXT)
    subprocess.run([sys.executable, '-m', 'orchestration.prepare', 'container_smoke',
                    '--target-skills', '3', '--max-skills', '8', '--max-topics', '4',
                    '--scope', 'Practical introductory Python lists, tuples and dictionaries only.'], check=True)


if __name__ == '__main__':
    main()
