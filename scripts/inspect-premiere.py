"""Read Premiere inventory or sequence evidence to JSON without opening Adobe."""

import argparse
import collections
import gzip
import hashlib
import json
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

TICKS_PER_SECOND = 254016000000


def integer(node, path):
    value = node.findtext(path)
    return int(value) if value else None


def seconds(ticks):
    return None if ticks is None else ticks / TICKS_PER_SECOND


def span(node, start_name="Start", end_name="End"):
    start = integer(node, start_name)
    end = integer(node, end_name)
    return {"start_ticks": start, "end_ticks": end,
            "start_seconds": seconds(start), "end_seconds": seconds(end)}


class Timeline:
    def __init__(self, root):
        self.root = root
        self.ids = {node.attrib["ObjectID"]: node for node in root if "ObjectID" in node.attrib}
        self.uids = {node.attrib["ObjectUID"]: node for node in root if "ObjectUID" in node.attrib}

    def resolve(self, pointer):
        if pointer is None:
            return None
        if "ObjectRef" in pointer.attrib:
            return self.ids[pointer.attrib["ObjectRef"]]
        return self.uids[pointer.attrib["ObjectURef"]]

    def effects(self, chain):
        if chain is None:
            return []
        return [self.effect(self.resolve(pointer))
                for pointer in chain.findall("ComponentChain/Components/Component")]

    def effect(self, node):
        component = node.find("Component")
        if component is None:
            component = node
        params = []
        for pointer in component.findall("Params/Param"):
            param = self.resolve(pointer)
            record = {"object_id": param.attrib.get("ObjectID"), "type": param.tag}
            # Keep numeric keyframe rows verbatim, including interpolation/tangents.
            # Arbitrary binary values are left in the original file.
            for field in ("Name", "ParameterID", "IsTimeVarying", "CurrentValue",
                          "StartKeyframe", "StartKeyframePosition", "Keyframes", "Keyframe"):
                value = param.findtext(field)
                if value:
                    record[field] = value
            opaque = param.find("StartKeyframeValue")
            if opaque is not None:
                record["opaque_value"] = dict(opaque.attrib)
            params.append(record)
        return {
            "object_id": node.attrib.get("ObjectID"), "type": node.tag,
            "name": component.findtext("DisplayName"), "match": node.findtext("MatchName"),
            "bypass": component.findtext("Bypass"), "parameters": params,
        }

    def item(self, node):
        item = node.find("ClipTrackItem")
        if item is None:
            item = node.find("DataClipTrackItem/ClipTrackItem")
        track_item = item.find("TrackItem")
        sub = self.resolve(item.find("SubClip"))
        clip = self.resolve(sub.find("Clip"))
        clip_details = clip.find("Clip")
        if clip_details is None:
            clip_details = clip.find("DataClip/Clip")
        source = self.resolve(clip_details.find("Source"))
        media, nested = None, None
        if source is not None:
            media = self.resolve(source.find("MediaSource/Media"))
            nested = self.resolve(source.find("SequenceSource/Sequence"))
        return {
            "object_id": node.attrib["ObjectID"], "name": sub.findtext("Name"),
            "timeline": span(track_item),
            "source_range": span(clip_details, "InPoint", "OutPoint"),
            "source_type": None if source is None else source.tag,
            "media": None if media is None else {
                "title": media.findtext("Title"),
                "relative_path": media.findtext("RelativePath"),
                "saved_path": media.findtext("ActualMediaFilePath") or media.findtext("FilePath"),
                "start_ticks": integer(media, "Start"),
            },
            "nested_sequence": None if nested is None else nested.attrib["ObjectUID"],
            "clip_properties": {child.tag: child.text for child in clip_details
                                if child.tag in ("PlaybackSpeed", "Gain", "AdjustmentLayer")},
            "track_item_properties": {child.tag: child.text for child in track_item
                                      if child.tag not in ("Start", "End", "Node")},
            "transition_links": {name: child.attrib.get("ObjectRef")
                                 for name in ("HeadTransition", "TailTransition")
                                 if (child := item.find(name)) is not None},
            "effects": self.effects(self.resolve(item.find("ComponentOwner/Components"))),
        }

    def transition(self, node):
        item = node.find("TransitionTrackItem")
        effect = self.resolve(node.find("VideoFilterComponent"))
        return {
            "object_id": node.attrib["ObjectID"], "name": item.findtext("DisplayName"),
            "match": item.findtext("MatchName"), "timeline": span(item.find("TrackItem")),
            "placement": {child.tag: child.text for child in item if child.tag in
                          ("Alignment", "HasOutgoingClip", "HasIncomingClip")},
            "settings": {child.tag: child.text for child in node
                         if child.tag != "TransitionTrackItem" and not child.attrib},
            "effect": None if effect is None else self.effect(effect),
        }

    def track(self, node, index, kind):
        clip_track = node.find("ClipTrack")
        if clip_track is None:
            clip_track = node.find("DataClipTrack/ClipTrack")
        if clip_track is None:
            raise ValueError(f"Unknown track layout: {node.tag}")
        return {
            "kind": kind, "index": int(index) + 1, "type": node.tag,
            "muted": clip_track.findtext("Track/IsMuted"),
            "name": clip_track.findtext("Track/Node/Properties/MZ.TrackName"),
            "items": [self.item(self.resolve(pointer))
                      for pointer in clip_track.findall("ClipItems/TrackItems/TrackItem")],
            "transitions": [self.transition(self.resolve(pointer))
                            for pointer in clip_track.findall("TransitionItems/TrackItems/TrackItem")],
        }

    def sequence(self, node):
        tracks = []
        frame_ticks, frame_rect = None, None
        for ref in node.findall("TrackGroups/TrackGroup/Second"):
            group = self.resolve(ref)
            kind = group.tag.removesuffix("TrackGroup").lower()
            if kind == "video":
                frame_ticks = integer(group, "TrackGroup/FrameRate")
                frame_rect = group.findtext("FrameRect")
            tracks.extend(self.track(self.resolve(pointer), pointer.attrib["Index"], kind)
                          for pointer in group.findall("TrackGroup/Tracks/Track"))
        end = max((event["timeline"]["end_ticks"]
                   for track in tracks for event in track["items"] + track["transitions"]), default=0)
        return {
            "name": node.findtext("Name"), "uid": node.attrib["ObjectUID"],
            "ticks_per_frame": frame_ticks, "fps": str(Fraction(TICKS_PER_SECOND, frame_ticks))
            if frame_ticks else None,
            "frame_rect": frame_rect, "last_event_end_ticks": end,
            "last_event_end_seconds": seconds(end), "tracks": tracks,
        }


def inspect(project, timeline=False):
    compressed = project.read_bytes()
    data = gzip.decompress(compressed) if compressed.startswith(b"\x1f\x8b") else compressed
    root = ET.fromstring(data)
    if root.tag != "PremiereData":
        raise ValueError(f"Expected PremiereData XML, found {root.tag}")
    effects = collections.Counter(e.text for e in root.iter("MatchName") if e.text and e.text.strip())
    report = {
        "source": str(project.resolve()), "sha256": hashlib.sha256(compressed).hexdigest(),
        "xml_bytes": len(data), "effects": dict(effects),
        "sources": sorted({e.text for e in root.iter("FilePath") if e.text}),
        "boundary": ("Global counts include nested or unused objects. Sequence rows describe saved "
                     "placements and settings. They do not determine visible pixels or import effects."),
    }
    if timeline:
        graph = Timeline(root)
        report["ticks_per_second"] = TICKS_PER_SECOND
        report["sequences"] = [graph.sequence(node) for node in root.findall("Sequence")]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--timeline", action="store_true", help="Follow sequence, track, clip and effect references")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new inventory filename")
    try:
        report = inspect(args.project, args.timeline)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as output:
            output.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    except (OSError, ValueError, KeyError, ET.ParseError) as error:
        parser.error(str(error))
    print(args.output)


if __name__ == "__main__":
    main()
