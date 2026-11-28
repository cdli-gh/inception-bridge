"""INCEpTION project archives made from the versioned templates.

The templates in project-template/ carry the layer configuration and
no account names. Who manages a project is said where the project is
made: ``INCEPTION_PROJECT_MANAGERS`` names the INCEpTION accounts,
separated by commas, and each gets the three project roles in the
archive that is imported.
"""

from __future__ import annotations

import copy
import io
import json
import os
import zipfile
from pathlib import Path

from .passes import PASSES
from .webanno_tsv import (CDLI_COMPUTED_TYPE, CDLI_WORD_TYPE,
                          DEPENDENCY_TYPE, LEMMA_TYPE, POS_TYPE)

NAME_OF_THE_PROJECT_FILE_IN_THE_ARCHIVE = "exportedproject.json"
ENVIRONMENT_VARIABLE_OF_THE_PROJECT_MANAGERS = "INCEPTION_PROJECT_MANAGERS"
PROJECT_ROLES_OF_A_MANAGER = ("ADMIN", "CURATOR", "USER")


NAME_OF_THE_PROJECT_WITH_EVERY_FIELD = "parts"
ENVIRONMENT_VARIABLE_OF_THE_KEY_OF_THE_LOOKUP_LISTS = "INCEPTION_LOOKUP_KEY"
HEADER_OF_THE_KEY_OF_THE_LOOKUP_LISTS = "X-Api-Key"

PARTS_OF_SPEECH = (
    "N", "V", "NU", "AJ", "AV", "CNJ", "DET", "J", "PRP", "IP", "DP",
    "RP", "QP", "XP", "MOD", "PN", "DN", "RN", "SN", "GN", "MN", "TN",
    "WN", "EN", "AN", "CN", "FN", "LN", "ON", "QN", "YN")
LANGUAGES_OF_A_WORD = (
    "sux", "sux-x-emesal", "akk", "akk-x-oldbab", "akk-x-neoass", "elx",
    "hit", "qpc", "qpe", "uga", "arc")
ROLES_OF_PERSONS = (
    "giver", "receiver", "conveyor", "sealer", "overseer", "authoriser",
    "witness", "on_behalf_of")
ROLES_OF_THINGS = (
    "theme", "price", "purpose", "material", "product", "means")
FRAMES = (
    "RECEIVE", "DELIVER", "EXPEND", "ALLOCATE_RATION", "REPORT_TOTAL")
REFUSAL_OF_A_ROLE_OR_FRAME = "none"

TAG_SETS_OF_THE_WORD_IN_PARTS = {
    "CDLI parts of speech": PARTS_OF_SPEECH,
    "CDLI languages": LANGUAGES_OF_A_WORD,
    "CDLI roles": ROLES_OF_PERSONS + ROLES_OF_THINGS
    + (REFUSAL_OF_A_ROLE_OR_FRAME,),
    "CDLI frames": FRAMES + (REFUSAL_OF_A_ROLE_OR_FRAME,),
}

# feature name -> (name shown, type, tag set, lookup list)
FEATURES_OF_THE_WORD_IN_PARTS = {
    "lemma": ("Lemma", "lookup:string", None, "lemma"),
    "bearer": ("Bearer", "lookup:string", None, "bearer"),
    "pos": ("Part of speech", "uima.cas.String",
            "CDLI parts of speech", None),
    "morph": ("Morphology (~ = the lemma)", "uima.cas.String", None,
              None),
    "labels": ("Labels (~ = the part of speech)", "uima.cas.String",
               None, None),
    "lang": ("Language of the word", "uima.cas.String",
             "CDLI languages", None),
    "sentStart": ("Sentence start", "uima.cas.Boolean", None, None),
    "person": ("Person meant", "lookup:string", None, "bearer"),
    "role": ("Role", "uima.cas.String", "CDLI roles", None),
    "frame": ("Frame", "uima.cas.String", "CDLI frames", None),
    "misc": ("Other MISC items", "uima.cas.String", None, None),
}

FEATURES_OPEN_IN_A_PASS = {
    "words": ("lemma", "bearer", "pos", "lang", "person"),
    "quantities": ("lemma",),
    "morphology": ("morph", "labels"),
    "syntax": ("sentStart",),
    "roles": ("labels", "role", "frame"),
}
FEATURES_ON_THE_LABEL_IN_A_PASS = {
    "words": ("lemma", "pos"),
    "quantities": ("lemma",),
    "morphology": ("morph", "labels"),
    "syntax": (),
    "roles": ("role", "frame"),
}
PASSES_THAT_DRAW_ARCS = ("quantities", "syntax")
BUILT_IN_LAYERS_SWITCHED_OFF = (
    "de.tudarmstadt.ukp.dkpro.core.api.syntax.type.chunk.Chunk",
    "de.tudarmstadt.ukp.dkpro.core.api.coref.type.Coreference",
    "de.tudarmstadt.ukp.dkpro.core.api.ner.type.NamedEntity",
    "de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.SurfaceForm",
    "de.tudarmstadt.ukp.dkpro.core.api.transform.type"
    ".SofaChangeAnnotation",
    "de.tudarmstadt.ukp.dkpro.core.api.lexmorph.type.morph"
    ".MorphologicalFeatures",
    "de.tudarmstadt.ukp.dkpro.core.api.semantics.type.SemPred",
    "de.tudarmstadt.ukp.dkpro.core.api.semantics.type.SemArg",
)


def project_of_a_pass(template: dict, annotation_pass: str | None,
                      address_of_the_lookup_lists: str | None,
                      key_of_the_lookup_lists: str | None = None) -> dict:
    """The INCEpTION project of one language and pass, made from the
    versioned template of that language.

    The CDLI Word layer gets the word in parts; the fields of the other
    passes are switched off and left out of the labels; the word ID
    sits on a read-only layer; arcs can be drawn in the passes that
    work on them only. With no pass every field is open. Without an
    address for the lookup lists, lemma, bearer and person are typed.
    The key, when given, is sent by INCEpTION to the lists in the
    header the site asks for.

    The INCEpTION instance must have the lookup feature switched on
    (``annotation.feature-support.lookup.enabled=true``); otherwise it
    takes the project and drops the lookup fields without a word.
    """
    if annotation_pass is not None and annotation_pass not in PASSES:
        raise ValueError(f"{annotation_pass!r} is no pass")
    project = copy.deepcopy(template)
    language_of_the_project = str(project["name"]).split(" - ")[0]
    project["name"] = (
        f"{language_of_the_project} - "
        f"{annotation_pass or NAME_OF_THE_PROJECT_WITH_EVERY_FIELD}")
    project["slug"] = None
    project["tag_sets"] = list(project["tag_sets"]) + [
        {"name": name, "description": name, "language": None,
         "tags": [{"tag_name": tag, "tag_description": tag}
                  for tag in tags],
         "create_tag": False}
        for name, tags in TAG_SETS_OF_THE_WORD_IN_PARTS.items()]

    word_layer = next(layer for layer in project["layers"]
                      if layer["name"] == CDLI_WORD_TYPE)
    feature_like_the_others = copy.deepcopy(word_layer["features"][0])
    open_features = FEATURES_OPEN_IN_A_PASS.get(
        annotation_pass or "", tuple(FEATURES_OF_THE_WORD_IN_PARTS))
    features_on_the_label = FEATURES_ON_THE_LABEL_IN_A_PASS.get(
        annotation_pass or "", ("lemma", "pos"))

    authentication_of_the_lookup_lists: dict = {
        "authenticationType": None}
    if key_of_the_lookup_lists:
        authentication_of_the_lookup_lists = {
            "authenticationType": "HEADER",
            "authentication": {
                "type": "Header",
                "header": HEADER_OF_THE_KEY_OF_THE_LOOKUP_LISTS,
                "value": key_of_the_lookup_lists}}

    def feature(name: str, name_shown: str, type_of_the_value: str,
                tag_set: str | None, lookup_list: str | None,
                is_open: bool, on_the_label: bool) -> dict:
        made = copy.deepcopy(feature_like_the_others)
        if lookup_list is not None and not address_of_the_lookup_lists:
            lookup_list = None
            type_of_the_value = "uima.cas.String"
        made.update({
            "name": name, "uiName": name_shown,
            "type": type_of_the_value, "description": name_shown,
            "tag_set": None if tag_set is None else {
                "name": tag_set, "description": None, "language": None,
                "tags": [], "create_tag": False},
            "traits": None if lookup_list is None else json.dumps({
                "remoteUrl": f"{str(address_of_the_lookup_lists).rstrip('/')}"
                             f"/{lookup_list}",
                "limit": 20, "includeQueryContext": True,
                **authentication_of_the_lookup_lists}),
            "enabled": is_open, "visible": on_the_label,
            "include_in_hover": is_open, "curatable": True})
        return made

    word_layer["features"] = [
        feature(name, name_shown, type_of_the_value, tag_set,
                lookup_list, name in open_features,
                name in features_on_the_label)
        for name, (name_shown, type_of_the_value, tag_set, lookup_list)
        in FEATURES_OF_THE_WORD_IN_PARTS.items()]
    word_layer["description"] = (
        "The word in parts (cdli-gh/inception-bridge "
        "docs/CONVENTIONS.md)")

    computed_layer = copy.deepcopy(word_layer)
    computed_layer.update({
        "name": CDLI_COMPUTED_TYPE, "uiName": "CDLI word ID",
        "readonly": True,
        "description": "Identity of the word; never edited",
        "features": [feature("cdliId", "Word ID", "uima.cas.String",
                             None, None, True, False)]})
    project["layers"].append(computed_layer)

    for layer in project["layers"]:
        if layer["name"] in BUILT_IN_LAYERS_SWITCHED_OFF:
            layer["enabled"] = False
        if layer["name"] in (LEMMA_TYPE, POS_TYPE):
            layer["readonly"] = True
            shows_what_the_pass_cannot_edit = annotation_pass != "words"
            for built_in_feature in layer.get("features", []):
                built_in_feature["visible"] = \
                    shows_what_the_pass_cannot_edit
        if layer["name"] == DEPENDENCY_TYPE:
            layer["readonly"] = annotation_pass is not None \
                and annotation_pass not in PASSES_THAT_DRAW_ARCS
        layer["project_name"] = project["name"]
        for feature_of_the_layer in layer.get("features", []):
            feature_of_the_layer["project_name"] = project["name"]
    return project


def project_managers_of_the_environment() -> list[str]:
    names = os.environ.get(ENVIRONMENT_VARIABLE_OF_THE_PROJECT_MANAGERS, "")
    return [name.strip() for name in names.split(",") if name.strip()]


def project_with_its_managers(template: dict,
                              project_managers: list[str]) -> dict:
    project = dict(template)
    project["project_permissions"] = [
        {"level": role, "user": manager}
        for manager in project_managers
        for role in PROJECT_ROLES_OF_A_MANAGER]
    project["project_users"] = []
    return project


def project_archive(template_file: Path,
                    project_managers: list[str],
                    annotation_pass: str | None = None,
                    address_of_the_lookup_lists: str | None = None,
                    word_in_parts: bool = False,
                    key_of_the_lookup_lists: str | None = None) -> bytes:
    """The zip archive INCEpTION imports, as bytes.

    For a pass, with an address for the lookup lists, or when asked,
    the project gets the word in parts (layer schema v2); otherwise it
    is the template as it stands (schema v1).
    """
    template = json.loads(template_file.read_text(encoding="utf-8"))
    if word_in_parts or annotation_pass is not None \
            or address_of_the_lookup_lists is not None:
        template = project_of_a_pass(template, annotation_pass,
                                     address_of_the_lookup_lists,
                                     key_of_the_lookup_lists)
    archive_in_memory = io.BytesIO()
    with zipfile.ZipFile(archive_in_memory, "w",
                         zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            NAME_OF_THE_PROJECT_FILE_IN_THE_ARCHIVE,
            json.dumps(project_with_its_managers(template,
                                                 project_managers),
                       ensure_ascii=False, indent=2))
    return archive_in_memory.getvalue()
