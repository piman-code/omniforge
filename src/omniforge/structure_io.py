"""Descriptor-safe full-tree paths, including preserved hidden originals."""
import os,stat
from pathlib import Path
from contextlib import contextmanager
from .markdown_privacy import directory_fd

def relative(value):
 if not isinstance(value,str) or not value or Path(value).is_absolute() or '\\' in value or any(ord(c)<32 or ord(c)==127 for c in value) or any(p in ('','.','..') for p in value.split('/')):raise ValueError('NOTE_OPERATIONS_PATH_INVALID')
 return value

@contextmanager
def open_file(root,name):
 fd=directory_fd(root)
 try:
  parts=relative(name).split('/')
  for part in parts[:-1]:
   child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=child
  source=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
  if not stat.S_ISREG(os.fstat(source).st_mode):os.close(source);raise ValueError('NOTE_OPERATIONS_SOURCE_TYPE_INVALID')
  with os.fdopen(source,'rb') as handle:yield handle
 finally:os.close(fd)

@contextmanager
def write_file(root,name):
 fd=directory_fd(root)
 try:
  parts=relative(name).split('/')
  for part in parts[:-1]:
   try:os.mkdir(part,0o700,dir_fd=fd)
   except FileExistsError:pass
   child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=child
  target=os.open(parts[-1],os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
  with os.fdopen(target,'wb') as handle:yield handle
 finally:os.close(fd)
