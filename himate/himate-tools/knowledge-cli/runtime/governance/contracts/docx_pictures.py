"""Keep DOCX picture locations while omitting decorative image assets."""

from base64 import b64decode
from functools import cache
from io import BytesIO
from pathlib import Path

from .runtime import native_path
from .validation import ContractError, sha256_bytes


_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_VML = "{urn:schemas-microsoft-com:vml}"
_OFFICE = "{urn:schemas-microsoft-com:office:office}"
_VML_LAYOUT = {"id", "type", "style", "coordsize", "coordorigin", _OFFICE + "spid",
               _OFFICE + "allowincell", _OFFICE + "allowoverlap"}
_WORD_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
_PICTURE = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"
_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_BLIP = _DRAWING + "blip"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_EMBED = _REL + "embed"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_ALTERNATE = _MC + "AlternateContent"
_WPS_URI = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
_WPS = "{" + _WPS_URI + "}"
_SHAPE_PROPERTIES = {_WPS + name for name in ("cNvSpPr", "spPr", "style", "bodyPr")}
_W10 = "{urn:schemas-microsoft-com:office:word}"
_PNG_DATA = "data:image/png;base64,"


@cache
def docx_picture_backend():
    """Load the DOCX backend when the converter selects Word input."""
    from docling.backend.docx.drawingml import utils as drawingml
    from docling.backend.msword_backend import MsWordDocumentBackend
    from docx.text.paragraph import Paragraph
    from docx.text.run import Run

    class DocxPictureBackend(MsWordDocumentBackend):
        """Track individual body embeddings before Docling separates content layers."""

        def _body_embeddings(self, element):
            if element.tag == _ALTERNATE:
                branch = self._select_alternate_content_branch(element)
                if branch is not None:
                    yield from self._body_embeddings(branch)
                return
            if element.tag == _BLIP and element.get(_EMBED):
                yield element
            for child in element:
                yield from self._body_embeddings(child)

        def convert(self):
            self.body_pictures = dict.fromkeys(self._body_embeddings(self.docx_obj.element.body))
            self.omitted_pictures = set()
            self.libreoffice_missing = set()
            return super().convert()

        def _is_invisible_spacer(self, image):
            if image is None:
                return False
            if image.mode in {"RGBA", "LA"}:
                return image.getchannel("A").getextrema() == (0, 0)
            return image.mode == "RGB" and image.getextrema() == ((255, 255),) * 3

        def _add_picture_to_doc(self, doc, parent, pil_image, is_spacer=False):
            ref = super()._add_picture_to_doc(doc, parent, pil_image, is_spacer=is_spacer)
            if is_spacer:
                self.omitted_pictures.add(ref.cref)
            return ref

        def _record_omitted_pictures(self, elements, refs):
            for element, ref in zip(elements or (), refs, strict=True):
                if _drawing_hidden(element) or _empty_vml_placeholder(element):
                    self.omitted_pictures.add(ref.cref)
                    continue
                if not self._uses_hidden_text:
                    continue
                run = next(element.iterancestors(_WORD + "r"), None)
                paragraph = next(element.iterancestors(_WORD + "p"), None)
                if run is not None and paragraph is not None:
                    paragraph = Paragraph(paragraph, self.docx_obj)
                    if self._is_hidden_run(Run(run, paragraph), self._get_style_chain(paragraph.style)):
                        self.omitted_pictures.add(ref.cref)

        def _handle_pictures(self, drawing_blip, doc):
            refs = super()._handle_pictures(drawing_blip, doc)
            for element, ref in zip(drawing_blip or (), refs, strict=True):
                if element in self.body_pictures:
                    self.body_pictures[element] = ref.cref
            self._record_omitted_pictures(drawing_blip, refs)
            return refs

        def _handle_vml_pictures(self, vml_imagedatas, doc):
            refs = super()._handle_vml_pictures(vml_imagedatas, doc)
            self._record_omitted_pictures(vml_imagedatas, refs)
            return refs

        def _convert_elements_via_docx(self, elements, element_tag=None):
            image = super()._convert_elements_via_docx(elements, element_tag=element_tag)
            if (image is None and self.docx_to_pdf_converter is None
                    and not isinstance(elements, list) and elements in self.body_pictures):
                relation = self.docx_obj.part.rels.get(elements.get(_EMBED))
                if (relation is not None and not relation.is_external
                        and Path(relation.target_part.partname).suffix.lower() in {".emf", ".wmf"}
                        and drawingml.get_libreoffice_cmd() is None):
                    self.libreoffice_missing.add(elements)
            return image

    return DocxPictureBackend


def _empty_vml_placeholder(element):
    # Docling emits the same empty picture for an unused Word placeholder and
    # for a broken image relationship. Only omit a demonstrably empty source.
    if element.tag != _VML + "imagedata" or len(element) or (element.text or "").strip():
        return False
    if any(key != _OFFICE + "title" or value.strip() for key, value in element.items()):
        return False
    shape = element.getparent()
    if shape is None or shape.tag != _VML + "shape" or (shape.text or "").strip():
        return False
    pict = shape.getparent()
    if pict is None or pict.tag != _WORD + "pict":
        return False
    # Even a minimal fallback must be checked against its sibling Choice.
    fallback = pict.getparent()
    if fallback is not None and fallback.tag == _MC + "Fallback":
        return _hidden_shape_fallback(pict, shape, element)
    return (all(child is element or child.tag in {_OFFICE + "lock", _W10 + "wrap"} for child in shape)
            and all(key in _VML_LAYOUT or (key in {"alt", "title"} and not value.strip())
                    for key, value in shape.items()))


def _shape_properties_only(wsp):
    # Word stores geometry, fills and text layout under the shape properties.
    # A nested bitmap fill is image evidence even if its blip is missing.
    if wsp.tag != _WPS + "wsp" or any(child.tag not in _SHAPE_PROPERTIES for child in wsp):
        return False
    for prop in wsp:
        for node in prop.iterdescendants():
            if (not isinstance(node.tag, str) or not node.tag.startswith(_DRAWING)
                    or node.tag in {_DRAWING + "blipFill", _DRAWING + "graphic", _DRAWING + "txBody"}):
                return False
    return not any(text.strip() for text in wsp.itertext())


def _hidden_shape_fallback(pict, shape, image):
    # Word can store one hidden shape twice. Docling reports its empty VML
    # fallback as a picture, but the visibility flag lives on the sibling anchor.
    fallback = pict.getparent()
    if fallback is None or fallback.tag != _MC + "Fallback" or len(fallback) != 1 or len(pict) != 1:
        return False
    block = fallback.getparent()
    if (block is None or block.tag != _ALTERNATE or len(block) != 2
            or block[0].tag != _MC + "Choice" or block[1] is not fallback):
        return False
    choice = block[0]
    anchor = choice.find(f"{_WORD}drawing/{_WORD_DRAWING}anchor")
    if anchor is None or len(choice) != 1 or len(choice[0]) != 1:
        return False
    if not any(node is not None and node.get("hidden") in {"1", "true"}
               for node in (anchor, anchor.find(_WORD_DRAWING + "docPr"))):
        return False
    graphics = anchor.findall(_DRAWING + "graphic")
    if len(graphics) != 1 or len(graphics[0]) != 1:
        return False
    data = graphics[0][0]
    if data.tag != _DRAWING + "graphicData" or data.get("uri") != _WPS_URI or len(data) != 1:
        return False
    if not _shape_properties_only(data[0]):
        return False

    layout = {_VML + "path", _VML + "fill", _VML + "stroke", _OFFICE + "lock", _W10 + "anchorlock", _W10 + "wrap"}
    if any(child is not image and (child.tag not in layout or len(child)) for child in shape):
        return False
    for node in block.iter():
        if node.tag in {_BLIP, _WORD + "t", _DRAWING + "t", _WORD + "object", _VML + "textbox"}:
            return False
        if any(key.startswith(_REL) or key.rsplit("}", 1)[-1].lower() in {"src", "href", "relid", "embed", "link"}
               for key in node.attrib):
            return False
    return True


def _drawing_hidden(element):
    frame = next(element.iterancestors(_WORD_DRAWING + "inline", _WORD_DRAWING + "anchor"), None)
    picture = next(element.iterancestors(_PICTURE + "pic"), None)
    frame_props = frame.find(_WORD_DRAWING + "docPr") if frame is not None else None
    picture_props = picture.find(f"{_PICTURE}nvPicPr/{_PICTURE}cNvPr") if picture is not None else None
    return any(props is not None and props.get("hidden") in {"1", "true"} for props in (frame_props, picture_props))


def _in_page_header(picture, document):
    from docling_core.types.doc import ContentLayer, GroupItem

    node = picture
    while node.parent is not None:
        node = node.parent.resolve(document)
        if isinstance(node, GroupItem) and node.content_layer == ContentLayer.FURNITURE and node.name == "page header":
            return True
    return False


def _png_bytes(picture, limit):
    from PIL import Image

    uri = str(picture.image.uri) if picture.image else ""
    if not uri.startswith(_PNG_DATA):
        return None
    encoded = uri[len(_PNG_DATA):]
    if len(encoded) > limit * 4 // 3 + 4:
        raise ContractError("PARSE_OUTPUT_LIMIT", "DOCX picture exceeds max_output_bytes", picture.self_ref)
    try:
        data = b64decode(encoded, validate=True)
        with Image.open(BytesIO(data), formats=("PNG",)) as image:
            image.verify()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    return data


def export_docx(document, backend, output, layers, *, max_bytes, max_images):
    """Write local PNGs once, keeping the original references for every picture node."""
    from docling_core.transforms.serializer.common import create_ser_result
    from docling_core.transforms.serializer.markdown import MarkdownDocSerializer, MarkdownParams, MarkdownPictureSerializer
    from docling_core.types.doc import ContentLayer, ImageRefMode

    class PictureSerializer(MarkdownPictureSerializer):
        def __init__(self, omitted):
            self.omitted = omitted

        def _serialize_image_part(self, *, item, **kwargs):
            if item.self_ref in self.omitted:
                return create_ser_result(text="", span_source=item)
            return super()._serialize_image_part(item=item, **kwargs)

    omitted = backend.omitted_pictures | {pic.self_ref for pic in document.pictures if _in_page_header(pic, document)}
    rendered, assets, total_bytes = set(), set(), 0
    for picture in document.pictures:
        if picture.self_ref in omitted:
            picture.image = None
            continue
        data = _png_bytes(picture, max_bytes)
        if data is None:
            picture.image = None
            continue
        ref = "images/" + sha256_bytes(data) + ".png"
        if ref not in assets:
            total_bytes += len(data)
            if total_bytes > max_bytes or len(assets) >= max_images:
                raise ContractError("PARSE_OUTPUT_LIMIT", "DOCX image assets exceed the output budget")
            destination = Path(native_path(output / ref))
            destination.parent.mkdir(exist_ok=True)
            destination.write_bytes(data)
            assets.add(ref)
        picture.image.uri = Path(ref)
        rendered.add(picture.self_ref)

    markdown = MarkdownDocSerializer(
        doc=document, picture_serializer=PictureSerializer(omitted=omitted),
        params=MarkdownParams(layers=layers or {ContentLayer.BODY}, image_mode=ImageRefMode.REFERENCED,
                              traverse_pictures=True, mark_meta=True),
    ).serialize().text
    exported = document.export_to_dict()
    for picture in exported.get("pictures", []):
        if picture.get("image"):
            picture["image"]["uri"] = picture["image"]["uri"].replace("\\", "/")
    accounted_for = rendered | omitted
    missing = sum(ref not in accounted_for for ref in backend.body_pictures.values())
    needs_libreoffice = any(backend.body_pictures[element] not in accounted_for
                            for element in backend.libreoffice_missing)
    return markdown, exported, omitted, missing, needs_libreoffice
