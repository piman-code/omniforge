"""Lossless bounded directory receipts with shared output-path prefixes.

The codec removes repeated path prefixes and repeated mapping hashes. Every
published file still has its exact path, size and SHA-256. Legacy receipts stay
byte compatible. Decoding is structural only; existing owner/output proof must
authorize all reads before a caller uses the expanded inventory.
"""
import json
import os
import posixpath
import re
from .markdown_privacy import relative

SCHEMA = 'omniforge.library-export.v1'
INVENTORY_SCHEMA = 'omniforge.library-inventory-prefix.v1'
MAX_RECEIPT_BYTES = 1024 * 1024
MAX_ROWS = 12000
MAX_PATH_BYTES = 4096
MAX_EXPANDED_PATH_BYTES = 32 * 1024 * 1024
PIN_MARKER_RESERVE_BYTES = 128
HEX64 = re.compile(r'[0-9a-f]{64}\Z')

def encoded(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()

def _invalid():
    raise ValueError('LIBRARY_RECEIPT_INVALID')

def _path(value):
    if not isinstance(value,str) or len(value.encode())>MAX_PATH_BYTES:
        _invalid()
    relative(value)
    return value

def _files(files):
    if not isinstance(files,list) or len(files)>MAX_ROWS:
        _invalid()
    seen=set()
    for item in files:
        if (not isinstance(item,dict) or set(item)!={'path','sha256','bytes'}
                or not HEX64.fullmatch(str(item.get('sha256','')))
                or type(item.get('bytes')) is not int or item['bytes']<0):
            _invalid()
        name=_path(item['path'])
        if name in seen:_invalid()
        seen.add(name)

def pack(receipt):
    """Return a canonical storage object; no asset content is loaded."""
    if not isinstance(receipt,dict):_invalid()
    if 'inventory' in receipt:
        # Validate compact input before allowing it through another writer.
        expand(receipt)
        return dict(receipt)
    # Pins are written before this fixed-size SHA marker is attached to the
    # database receipt. Reserve its space in both calls so codec selection is
    # independent of marker presence at the exact storage threshold.
    plain={k:v for k,v in receipt.items() if k!='_library_pin_sha256'}
    marker=receipt.get('_library_pin_sha256')
    if marker is not None and not HEX64.fullmatch(str(marker)):_invalid()
    if len(encoded(plain))+PIN_MARKER_RESERVE_BYTES<=MAX_RECEIPT_BYTES:
        if len(encoded(receipt))>MAX_RECEIPT_BYTES:raise ValueError('LIBRARY_OUTPUT_METADATA_LIMIT')
        return dict(receipt)
    if receipt.get('schema')!=SCHEMA or 'mapping' not in receipt:
        raise ValueError('LIBRARY_OUTPUT_METADATA_LIMIT')
    files=receipt.get('files');mapping=receipt['mapping']
    _files(files)
    if not isinstance(mapping,list) or len(mapping)!=len(files):_invalid()
    groups={}
    for item in files:
        name=item['path']
        groups.setdefault((posixpath.dirname(name),posixpath.splitext(name)[1]),[]).append(name)
    prefix_by_path={}
    for names in groups.values():
        prefix=os.path.commonprefix(names) if len(names)>1 else posixpath.dirname(names[0])+'/'
        for name in names:prefix_by_path[name]=prefix
    prefixes=sorted(set(prefix_by_path.values()))
    prefix_indices={value:index for index,value in enumerate(prefixes)}
    indices={item['path']:index for index,item in enumerate(files)}
    rows=[[prefix_indices[prefix_by_path[item['path']]],
           item['path'][len(prefix_by_path[item['path']]):],item['sha256'],item['bytes']]
          for item in files]
    mapped=[];originals=set();outputs=set()
    for item in mapping:
        if not isinstance(item,dict) or set(item)!={'original','output','sha256'}:_invalid()
        original=_path(item['original']);output=_path(item['output'])
        if original in originals or output in outputs or output not in indices:_invalid()
        index=indices[output]
        if item['sha256']!=files[index]['sha256']:_invalid()
        originals.add(original);outputs.add(output);mapped.append([original,index])
    result={k:v for k,v in receipt.items() if k not in ('files','mapping')}
    result['inventory']={'schema':INVENTORY_SCHEMA,'prefixes':prefixes,'files':rows,'mapping':mapped}
    if len(encoded(result))>MAX_RECEIPT_BYTES:
        raise ValueError('LIBRARY_OUTPUT_METADATA_LIMIT')
    return result

def expand(receipt):
    """Strict, bounded inverse. Integrity checks still occur at the caller."""
    if not isinstance(receipt,dict):_invalid()
    if 'inventory' not in receipt:return dict(receipt)
    if receipt.get('schema')!=SCHEMA or 'files' in receipt or 'mapping' in receipt:_invalid()
    if len(encoded(receipt))>MAX_RECEIPT_BYTES:raise ValueError('LIBRARY_OUTPUT_METADATA_LIMIT')
    table=receipt['inventory']
    if not isinstance(table,dict) or set(table)!={'schema','prefixes','files','mapping'} or table['schema']!=INVENTORY_SCHEMA:_invalid()
    prefixes,rows,mapped=table['prefixes'],table['files'],table['mapping']
    if (not isinstance(prefixes,list) or len(prefixes)>MAX_ROWS or not isinstance(rows,list)
            or len(rows)>MAX_ROWS or not isinstance(mapped,list) or len(mapped)!=len(rows)):_invalid()
    if any(not isinstance(p,str) or len(p.encode())>MAX_PATH_BYTES for p in prefixes):_invalid()
    if prefixes!=sorted(set(prefixes)):_invalid()
    files=[];path_bytes=0
    for row in rows:
        if (not isinstance(row,list) or len(row)!=4 or type(row[0]) is not int
                or not 0<=row[0]<len(prefixes) or not isinstance(row[1],str)):_invalid()
        name=prefixes[row[0]]+row[1]
        path_bytes+=len(name.encode())
        if path_bytes>MAX_EXPANDED_PATH_BYTES:_invalid()
        files.append({'path':name,'sha256':row[2],'bytes':row[3]})
    _files(files)
    mapping=[];originals=set();outputs=set()
    for row in mapped:
        if (not isinstance(row,list) or len(row)!=2 or type(row[1]) is not int
                or not 0<=row[1]<len(files)):_invalid()
        original=_path(row[0]);file=files[row[1]]
        if original in originals or row[1] in outputs:_invalid()
        originals.add(original);outputs.add(row[1])
        mapping.append({'original':original,'output':file['path'],'sha256':file['sha256']})
    result={k:v for k,v in receipt.items() if k!='inventory'}
    result.update(files=files,mapping=mapping)
    if pack(result)!=receipt:_invalid()
    return result

def dumps(receipt):
    return json.dumps(pack(receipt),ensure_ascii=False)
