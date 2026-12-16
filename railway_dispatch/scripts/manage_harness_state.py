"""Maintenance CLI: coordinated backup, verification and restore to a new directory."""
import argparse
import json
from harness.state_backup import create_backup,verify_backup,restore_backup


def main():
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    backup=commands.add_parser('backup');backup.add_argument('--state-dir',required=True)
    backup.add_argument('--chat-db',required=True);backup.add_argument('--destination',required=True)
    verify=commands.add_parser('verify');verify.add_argument('--bundle',required=True)
    restore=commands.add_parser('restore');restore.add_argument('--bundle',required=True);restore.add_argument('--destination',required=True)
    restore.add_argument('--inline-checkpoints',action='store_true',
                         help='Materialize checkpoint references into native inline records in the new restore directory')
    args=parser.parse_args()
    if args.command=='backup':result=create_backup(args.state_dir,args.chat_db,args.destination)
    elif args.command=='verify':result=verify_backup(args.bundle)
    else:result=restore_backup(args.bundle,args.destination,inline_checkpoints=args.inline_checkpoints)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
