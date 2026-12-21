"""Recover omitted, independently owned PPTX paragraphs inside their slide.

Only whole paragraphs absent from the native slide text are eligible. Partial
matches and ambiguous repeated stories stay held. No renderer or OCR is used.
"""
from collections import Counter
import hashlib
import html
import posixpath
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
from .quality import normalized

A='{http://schemas.openxmlformats.org/drawingml/2006/main}'
P='{http://schemas.openxmlformats.org/presentationml/2006/main}'
R='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
MAX_PACKAGE=512*1024*1024
MAX_PART=16*1024*1024
MAX_PARAGRAPHS=100000
MARKER=re.compile(r'(?m)^## 슬라이드 ([1-9][0-9]*)\s*$')

def _digest(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  while chunk:=f.read(1024*1024):h.update(chunk)
 return h.hexdigest()

def _inline(values):
 out=[]
 for item in values or []:
  if item.get('kind') in ('text','math'):out.append(item.get('text') or '')
  elif item.get('kind')=='line_break':out.append('\n')
  elif item.get('kind')=='link':out.append(_inline(item.get('content')))
 return ''.join(out)

def _paragraphs(value):
 result=[]
 if isinstance(value,list):
  for item in value:result.extend(_paragraphs(item))
 elif isinstance(value,dict):
  if value.get('kind') in ('paragraph','heading'):
   result.append(_inline(value.get('content')))
  else:
   for item in value.values():
    if isinstance(item,(list,dict)):result.extend(_paragraphs(item))
 return result

def _read(package,name):
 if name not in package.namelist() or package.getinfo(name).file_size>MAX_PART:
  raise ValueError('PPTX_BODY_RECOVERY_PART_LIMIT_OR_MISSING')
 return ET.fromstring(package.read(name))

def source_paragraphs(path,*,with_owners=False):
 """Return exact presentation-order slide, shape ID and paragraph identities."""
 rows=[];owners=[]
 with zipfile.ZipFile(path) as package:
  infos=package.infolist()
  if len(infos)>100000 or len({x.filename for x in infos})!=len(infos) or sum(x.file_size for x in infos)>MAX_PACKAGE:
   raise ValueError('PPTX_BODY_RECOVERY_PACKAGE_LIMIT_OR_DUPLICATE')
  presentation=_read(package,'ppt/presentation.xml')
  relationships=_read(package,'ppt/_rels/presentation.xml.rels')
  targets={};duplicates=set()
  for relationship in relationships:
   rid=relationship.get('Id')
   if rid in targets:duplicates.add(rid)
   targets[rid]=relationship
  slide_list=presentation.find(P+'sldIdLst')
  if slide_list is None or not 0<len(slide_list)<=1000:raise ValueError('PPTX_BODY_RECOVERY_SLIDE_LIMIT')
  visited=set()
  for ordinal,slide in enumerate(slide_list,1):
   rid=slide.get(R+'id');relationship=targets.get(rid)
   if (relationship is None or rid in duplicates or relationship.get('TargetMode')=='External'
       or not relationship.get('Type','').endswith('/slide')):raise ValueError('PPTX_BODY_RECOVERY_RELATIONSHIP_INVALID')
   target=relationship.get('Target','');part=posixpath.normpath(posixpath.join('ppt',target)) if not target.startswith('/') else target.lstrip('/')
   if not re.fullmatch(r'ppt/slides/[^/]+\.xml',part) or part in visited:raise ValueError('PPTX_BODY_RECOVERY_RELATIONSHIP_INVALID')
   visited.add(part);root=_read(package,part);parents={child:parent for parent in root.iter() for child in parent}
   owners.append({'ordinal':ordinal,'part':part,'relationship_id':rid})
   shape_ids=Counter(n.get('id') for n in root.iter(P+'cNvPr'))
   for shape in root.iter(P+'sp'):
    properties=shape.find(P+'nvSpPr');identifier=properties.find(P+'cNvPr') if properties is not None else None
    shape_id=identifier.get('id') if identifier is not None else None
    reasons=[]
    if not isinstance(shape_id,str) or not re.fullmatch(r'[0-9]{1,10}',shape_id) or shape_ids[shape_id]!=1:reasons.append('shape_identity_ambiguous')
    if identifier is not None and identifier.get('hidden') not in (None,'0','false'):reasons.append('source_shape_hidden_or_unknown')
    ancestor=parents.get(shape)
    while ancestor is not None:
     if ancestor.tag==P+'grpSp':
      props=ancestor.find(P+'nvGrpSpPr')
      group_id=props.find(P+'cNvPr') if props is not None else None
      if group_id is None:reasons.append('source_group_visibility_unverified')
      elif group_id.get('hidden') not in (None,'0','false'):reasons.append('source_group_hidden_or_unknown')
     ancestor=parents.get(ancestor)
    # Direct text-box paragraphs only; fields/drawing/table stories need their
    # own adapters and cannot silently become ordinary paragraph text.
    tx=shape.find(P+'txBody')
    if tx is None:continue
    for para_index,paragraph in enumerate(tx.findall(A+'p')):
     text=[];held=list(reasons);cached_fields=[]
     for inline_index,child in enumerate(paragraph):
      if child.tag==A+'r':
       ts=child.findall(A+'t')
       if len(ts)!=1 or any(n.tag not in (A+'rPr',A+'t') for n in child):held.append('complex_source_run')
       text.extend(n.text or '' for n in ts)
      elif child.tag==A+'br':text.append('\n')
      elif child.tag==A+'fld':
       ts=child.findall(A+'t')
       if len(ts)==1 and all(n.tag in (A+'rPr',A+'pPr',A+'t') for n in child):
        stored=ts[0].text or '';text.append(stored)
        cached_fields.append({'inline_index':inline_index,'field_id':child.get('id'),
            'field_type':child.get('type'),'stored_text_sha256':hashlib.sha256(stored.encode()).hexdigest(),
            'value_source':'literal_cached_source_xml_text','recalculated':False})
       else:held.append('source_field_or_control_unsupported')
      elif child.tag not in (A+'pPr',A+'endParaRPr'):held.append('source_field_or_control_unsupported')
     literal=''.join(text)
     if normalized(literal):
      rows.append({'slide':ordinal,'part':part,'relationship_id':rid,'shape_id':shape_id,'paragraph':para_index,'text':literal,'holds':sorted(set(held)),'cached_fields':cached_fields})
      if len(rows)>MAX_PARAGRAPHS:raise ValueError('PPTX_BODY_RECOVERY_PARAGRAPH_LIMIT')
 return (rows,owners) if with_owners else rows

def recover_pptx(source,markdown,document,*,expected_source_hash):
 source=Path(source)
 if source.is_symlink() or _digest(source)!=expected_source_hash:raise ValueError('PPTX_BODY_RECOVERY_SOURCE_CHANGED')
 rows,owners=source_paragraphs(source,with_owners=True);slides=document.get('slides',[]);structured=document.get('document',{});blocks=structured.get('blocks',[])
 report={'method':'source_relationship_owned_missing_whole_paragraphs','source_sha256':expected_source_hash,'source_paragraphs':len(rows),'recovered':[],'held':[],'quality_approved':False,'placement':'labelled_source_shape_paragraphs_at_end_of_exact_slide','within_slide_visual_order_verified':False,'original_markdown_preserved':True,'native_ir_preserved':True}
 markers=list(MARKER.finditer(markdown))
 if len(markers)!=len(slides) or [int(x.group(1)) for x in markers]!=list(range(1,len(slides)+1)):
  report['held'].append({'reason':'markdown_slide_boundaries_ambiguous'})
  if _digest(source)!=expected_source_hash:raise ValueError('PPTX_BODY_RECOVERY_SOURCE_CHANGED')
  return markdown,report
 next_start=0;ownership_valid=len(slides)==len(owners)
 for ordinal,slide in enumerate(slides,1):
  start=slide.get('block_start');end=slide.get('block_end_exclusive')
  if (not ownership_valid or type(start) is not int or type(end) is not int
      or start!=next_start or not 0<=start<end<=len(blocks)
      or any(slide.get(key)!=value for key,value in owners[ordinal-1].items())
      or blocks[start].get('kind')!='heading' or blocks[start].get('level')!=2
      or _inline(blocks[start].get('content'))!='슬라이드 '+str(ordinal)):
   ownership_valid=False;break
  next_start=end
 if not ownership_valid or next_start!=len(blocks):
  report['held'].append({'reason':'native_slide_heading_or_ranges_unverified'})
  if _digest(source)!=expected_source_hash:raise ValueError('PPTX_BODY_RECOVERY_SOURCE_CHANGED')
  return markdown,report
 by_slide={};selections={}
 for row in rows:by_slide.setdefault(row['slide'],[]).append(row)
 for ordinal,slide in enumerate(slides,1):
  owned=by_slide.get(ordinal,[]);start=slide.get('block_start');end=slide.get('block_end_exclusive')
  if slide.get('ordinal')!=ordinal or type(start) is not int or type(end) is not int or not 0<=start<end<=len(blocks) or any(row['part']!=slide.get('part') or row['relationship_id']!=slide.get('relationship_id') for row in owned):
   report['held'].append({'slide':ordinal,'reason':'native_slide_ownership_unverified'});continue
  source_counts=Counter(normalized(row['text']) for row in owned)
  native=[normalized(value) for value in _paragraphs(blocks[start+1:end]) if normalized(value)]
  native_counts=Counter(native)
  unmatched=[]
  for row in owned:
   value=normalized(row['text'])
   if native_counts[value]:native_counts[value]-=1
   else:unmatched.append(row)
  # Exact occurrence matches have already been allocated to other source
  # paragraphs. Only unallocated native paragraphs can be partial renderings
  # of a missing story; sharing a word with an intact paragraph is not loss.
  partial_candidates=[value for value,count in native_counts.items() if count]
  for row in unmatched:
   value=normalized(row['text']);identity={k:row[k] for k in ('slide','part','relationship_id','shape_id','paragraph')}
   holds=row['holds'][:]
   if source_counts[value]>1:holds.append('repeated_source_paragraph_owner_ambiguous')
   if len(value)<8:holds.append('short_source_paragraph_mapping_ambiguous')
   # Any long exact shared run can represent a partially converted paragraph.
   # Preserve it and hold recovery rather than duplicating the retained words.
   width=min(8,len(value));grams={value[i:i+width] for i in range(len(value)-width+1)}
   if any(value in n or n in value or any(n[i:i+width] in grams for i in range(max(0,len(n)-width+1))) for n in partial_candidates if n):holds.append('partial_native_paragraph_match')
   if holds:report['held'].append({**identity,'reason_codes':sorted(set(holds))});continue
   selections.setdefault(ordinal,[]).append(row)
   report['recovered'].append({**identity,'text_sha256':hashlib.sha256(row['text'].encode()).hexdigest(),'normalized_characters':len(value),'source_occurrences':source_counts[value],'native_exact_occurrences':0,'cached_fields':row['cached_fields']})
 out=[];cursor=0
 for index,marker in enumerate(markers):
  end=markers[index+1].start() if index+1<len(markers) else len(markdown)
  out.append(markdown[cursor:end]);cursor=end
  if selections.get(index+1):
   out.append('\n\n### 원문 도형의 누락 텍스트 보완\n\n> 같은 슬라이드의 원문 도형에서 읽은 텍스트입니다. 슬라이드 내부의 시각적 배치는 재현하지 않았습니다.\n')
   for row in selections[index+1]:
    out.append('\n도형 '+str(row['shape_id'])+' · 문단 '+str(row['paragraph']+1)+
        (' · 원문에 저장된 필드값 포함, 재계산 안 함' if row['cached_fields'] else '')+
        '\n\n<p>'+html.escape(row['text']).replace('\n','<br>')+'</p>\n')
 if _digest(source)!=expected_source_hash:raise ValueError('PPTX_BODY_RECOVERY_SOURCE_CHANGED')
 report['recovered_paragraphs']=len(report['recovered']);report['held_paragraphs']=len(report['held'])
 return ''.join(out) if report['recovered'] else markdown,report
