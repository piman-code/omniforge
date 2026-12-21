"""Inert existing reading nodes for the verified two-tree note links."""
import posixpath
from html import escape
from pathlib import PurePosixPath
import re
from urllib.parse import quote, unquote
from .reading import render

RASTER={'.png','.jpg','.jpeg','.webp','.gif'}

def preview(note,receipt,queue_id,job):
    assets={};images=set();rewrites={};urls={}
    parent=str(PurePosixPath(receipt['note_path']).parent)
    base='/api/library-queues/'+queue_id+'/jobs/'+job
    for i,file in enumerate(receipt['files']):
        name='asset/'+str(i)
        raster=PurePosixPath(file['path']).suffix.lower() in RASTER
        dummy='/api/queues/'+queue_id+'/jobs/'+job+'/artifacts/'+str(i)
        assets[name]=dummy
        urls[dummy]=base+('/assets/' if raster else '/files/')+str(i)
        if raster:images.add(name)
        relative=posixpath.relpath(file['path'],parent)
        rewrites[relative]=name
        rewrites[quote(relative,safe='/')]=name
    # Change verified local presentation destinations only. The stored note,
    # download bytes, literal body, owner and manifest remain exact.
    from markdown_it import MarkdownIt
    parser=MarkdownIt('commonmark',{'html':True}).enable('table')
    body=note
    if body.startswith('---\n'):
        end=body.find('\n---\n',4)
        if end!=-1:body=body[end+5:]
    tokens=parser.parse(body)
    def html(match):
        alias=rewrites.get(match.group(3)) or rewrites.get(unquote(match.group(3)))
        return match.group(1)+'='+match.group(2)+(alias or match.group(3))+match.group(2)
    def rewrite(tokens):
        for token in tokens:
            if token.type in ('link_open','image'):
                attr='src' if token.type=='image' else 'href'
                original=token.attrGet(attr)
                if original:
                    alias=rewrites.get(original) or rewrites.get(unquote(original))
                    if alias:
                        if token.type=='image' and alias not in images:
                            # Verified binary evidence is downloadable, never an image
                            # decoder input. Keep the committed Markdown unchanged.
                            label=parser.renderer.renderInlineAsText(token.children or [],parser.options,{})
                            token.type='html_inline';token.tag='';token.nesting=0;token.attrs={}
                            token.content='<a href="'+escape(alias,quote=True)+'">[첨부: '+escape(label or '보존된 파일')+']</a>'
                            token.children=None
                        else:token.attrSet(attr,alias)
            if token.type in ('html_inline','html_block'):
                token.content=re.sub(r'(src|href)=("|\')(.*?)\2',html,token.content)
            if token.children:rewrite(token.children)
    rewrite(tokens)
    shown=parser.renderer.render(tokens,parser.options,{})
    value=render(shown,assets,image_paths=images)
    def remap(nodes):
        for node in nodes:
            attrs=node.get('attrs',{})
            for name in ('href','src'):
                if attrs.get(name) in urls:attrs[name]=urls[attrs[name]]
            remap(node.get('children',[]))
    remap(value['nodes'])
    return value
