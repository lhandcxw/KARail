"""Local operator access to service logs, without assigning a user/task owner."""
import argparse
import json
from pathlib import Path

from harness.service_observations import ServiceObservationStore


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir',type=Path,required=True)
    parser.add_argument('--request-id')
    parser.add_argument('--after',type=int,default=0)
    parser.add_argument('--limit',type=int,default=50)
    args=parser.parse_args();path=args.state_dir/'service_observations.sqlite3'
    if not path.is_file():parser.error('Service observation database does not exist')
    store=ServiceObservationStore(path)
    if args.request_id:result=store.read(args.request_id)
    else:
        rows=store.list(after=args.after,limit=args.limit)
        result={'observation_scope':'local_service','requests':rows,
                'next_cursor':rows[-1]['seq'] if rows else args.after}
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
