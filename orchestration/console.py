"""Optional terminal client for the local workflow; no web server or routes."""
import argparse
import sys
from .factory import build_workflow


def show(events):
    try:
        for event in events:
            if event.type=='delta':
                print(event.text,end='',flush=True)
            elif event.type=='status':
                print(f'[{event.stage}]',file=sys.stderr,flush=True)
            elif event.type=='error':
                print(f'\nError ({event.error_code}): {event.text}',file=sys.stderr)
            elif event.type=='complete':
                print(f'\n\nSession: {event.reply.session_id}\n')
                return event.reply
    finally:
        events.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--student',required=True,help='Local learner name (not authentication)')
    parser.add_argument('--subject',default='python')
    parser.add_argument('--session',help='Resume an existing session owned by this learner')
    parser.add_argument('--database',default='data/tutorly.db')
    args=parser.parse_args()
    workflow=build_workflow(database=args.database)
    student=workflow.register_student(args.student)
    if args.session:
        reply=workflow.resume(student,args.session)
        print(reply.markdown)
    else:
        reply=show(workflow.stream_start(student,args.subject))
        if reply is None:return
    sid=reply.session_id
    print('Type quiz, progress, your five answers, or a study question. Type /quit to exit.')
    try:
        while True:
            message=input('You: ')
            if message.strip()=='/quit':break
            show(workflow.stream_respond(student,sid,message))
    except (EOFError,KeyboardInterrupt):
        print('\nSession saved. Resume with --session '+sid)


if __name__=='__main__':main()
