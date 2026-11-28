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
    parser.add_argument('--level',default='beginner_to_intermediate')
    parser.add_argument('--scope',help='Course scope; reference-only details can be recorded as out of scope')
    parser.add_argument('--target-skills',type=int,default=40)
    parser.add_argument('--max-skills',type=int,default=80)
    parser.add_argument('--max-topics',type=int,default=16)
    args=parser.parse_args()
    try:
        from agents.curriculum_outline import CurriculumPolicy
        policy=dict(level=args.level,target_skills=args.target_skills,max_skills=args.max_skills,max_topics=args.max_topics)
        if args.scope is not None:policy['scope']=args.scope
        policy=CurriculumPolicy.model_validate(policy).checked()
        preparer=SubjectPreparer(artifact_dir=args.artifacts,curriculum_dir=args.curricula,
            batch_chars=args.batch_chars,request_bytes=args.request_bytes,curriculum_policy=policy)
        if not args.status:
            curriculum=preparer.prepare(args.subject,version=args.version,refresh=args.refresh,
                restart=args.restart,rebuild_index=args.rebuild_index,
                regenerate_curriculum=args.regenerate_curriculum)
            print(f'Prepared {args.subject}: curriculum version {curriculum.version}',flush=True)
        print(json.dumps(preparer.status(args.subject),indent=2))
    except SubjectPreparationError as error:
        print(f'{error.code}: {error}',file=sys.stderr)
        return 2
    except ValueError:
        print('Invalid course policy or preparation limits; check level, scope, target and maximum sizes.',file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Preparation interrupted; repeat the same command to resume.',file=sys.stderr)
        return 130
    return 0


if __name__=='__main__':
    raise SystemExit(main())
