"""Explicit administration: python -m orchestration.prepare SUBJECT [--refresh]."""
import argparse
import json
import sys

from .preparation import SubjectPreparer, SubjectPreparationError


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('subject')
    parser.add_argument('--artifacts',help='Persistent prepared-subject directory')
    parser.add_argument('--curricula',help='Optional exported curriculum JSON directory')
    parser.add_argument('--version',type=int)
    parser.add_argument('--refresh',action='store_true',help='Check sources for changes; resume an interrupted refresh')
    parser.add_argument('--restart',action='store_true',help='Re-fetch sources instead of resuming a frozen failed job')
    parser.add_argument('--rebuild-index',action='store_true')
    parser.add_argument('--regenerate-curriculum',action='store_true')
    parser.add_argument('--status',action='store_true',help='Read persisted preparation status only')
    parser.add_argument('--batch-chars',type=int,default=24000)
    parser.add_argument('--request-bytes',type=int,default=96000)
    args=parser.parse_args()
    preparer=SubjectPreparer(artifact_dir=args.artifacts,curriculum_dir=args.curricula,
                            batch_chars=args.batch_chars,request_bytes=args.request_bytes)
    try:
        if not args.status:
            curriculum=preparer.prepare(args.subject,version=args.version,refresh=args.refresh,
                restart=args.restart,rebuild_index=args.rebuild_index,
                regenerate_curriculum=args.regenerate_curriculum)
            print(f'Prepared {args.subject}: curriculum version {curriculum.version}',flush=True)
        print(json.dumps(preparer.status(args.subject),indent=2))
    except SubjectPreparationError as error:
        print(f'{error.code}: {error}',file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Preparation interrupted; repeat the same command to resume.',file=sys.stderr)
        return 130
    return 0


if __name__=='__main__':
    raise SystemExit(main())
