"""Generate local replay cases and a normal manually issued plan."""
from argparse import ArgumentParser
from pathlib import Path
import json

from rowlens.vectors import SourceSet, project


CAPTURES = {
    "routine": ((61,61,19,19), (59,59,21,21)),
    "east": ((61,61,19,19), (59,59,21,21), (61,61,19,19),
             (59,59,21,21), (61,61,19,19), (59,59,21,21)),
    "west": ((61,59,19,21), (59,61,21,19), (61,59,19,21),
             (59,61,21,19), (61,59,19,21), (59,61,21,19)),
}


def put(directory, name, value):
    with (directory / (name + ".json")).open("w", encoding="ascii") as stream:
        json.dump(value, stream, ensure_ascii=True, indent=2, sort_keys=True)
        stream.write("\n")


def fixtures(directory):
    directory.mkdir(parents=True, exist_ok=True)
    source = SourceSet.decode({"model": "usearch-v5", "rows": [
        {"key": "a", "features": [6,2,2,0]}, {"key":"b", "features":[2,6,0,2]},
        {"key":"z", "features":[8,0,24,8]}, {"key":"peer-c", "features":[1,3,7,0]},
        {"key":"peer-d", "features":[0,20,8,6]},
    ]})
    put(directory, "registry", source.json())
    for name in ("routine", "east", "west"):
        put(directory, name, {"name":name, "source":source.signature, "model":source.model,
                              "rigs":["lane0"], "peers":["peer-c","peer-d"], "width":2})
        samples = []
        for run, frame in enumerate(CAPTURES[name]):
            for pos, anchor in enumerate(("a", "b")):
                ref = project(source.lookup(anchor)).coefficients
                for side, peer in enumerate(("peer-c", "peer-d")):
                    reading = frame[2*pos+side]
                    output = [reading, ref[0]+ref[1]-reading, ref[2], ref[3]]
                    samples.append({"bench":name, "rig":"lane0", "model":source.model, "run":run,
                                    "side":side, "width":2, "anchor":anchor, "slot":pos,
                                    "peer":peer, "reference":list(ref), "observed":output})
        for seq, rows in enumerate((samples[::2], samples[1::2])):
            with (directory/f"{name}-{seq}.ndjson").open("w", encoding="ascii") as stream:
                for row in rows:
                    stream.write(json.dumps(row, sort_keys=True) + "\n")
    put(directory,"initial",{"name":"initial", "model":source.model,"source":source.signature,
                             "layout":"flat", "groups":[["a","b"]], "sequence":1})
    put(directory,"ordinary",{"name":"ordinary", "model":source.model,"source":source.signature,
                              "layout":"native", "groups":[["a","b"]], "sequence":2})
    put(directory,"waiting",{"source":source.signature, "planned":["a","b"], "actual":["a","z"]})
    put(directory,"query",{"model":source.model,"vector":[0,0,5,0], "limit":4, "allow":[]})


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    fixtures(parser.parse_args().destination)
