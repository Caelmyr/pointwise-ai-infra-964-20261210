from rowlens.vectors import SourceSet, project


def catalog(**extra):
    rows = {"a":[6,2,2,0], "b":[2,6,0,2], "z":[8,0,24,8], "c":[3,1,2,1], "d":[-10,-3,0,7]}
    rows.update(extra)
    return SourceSet.decode({"model":"index-v1", "rows":[{"key":name,"features":value} for name,value in rows.items()]})


def prereg(source, name="normal", rigs=None):
    return {"name":name, "model":source.model,"source":source.signature,
            "rigs":["g0"] if rigs is None else rigs,"peers":["c","d"],"width":2}


def probe(source, name="normal", anchor="a", run=0, side=0, direction=1, **changes):
    intended = project(source.lookup(anchor)).coefficients
    observed = [intended[0]+direction, intended[1]-direction, *intended[2:]]
    event = {"bench":name,"model":source.model,"rig":"g0","run":run,"anchor":anchor,
             "peer":"c" if side == 0 else "d","side":side,"width":2,"slot":0 if anchor=="a" else 1,
             "reference":list(intended),"observed":observed}
    event.update(changes)
    return event


def samples(source, name="normal", alternate=False):
    return [probe(source, name, anchor, run, side, (-1)**(run+slot+(side if alternate else 0)))
            for run in range(6) for slot,anchor in enumerate(("a","b")) for side in (0,1)]


def release(source, name="old", sequence=1, layout="flat", groups=None):
    return {"name":name,"model":source.model,"source":source.signature, "layout":layout,
            "groups":[["a","b"]] if groups is None else groups, "sequence":sequence}


def request(allow=None, limit=4, vector=None, model="index-v1"):
    return {"model":model,"vector":[0,0,5,0] if vector is None else vector,
            "limit":limit,"allow":[] if allow is None else allow}


def ready(desk):
    book = catalog()
    desk.register(book.json())
    desk.register_bench(prereg(book))
    desk.receive("normal",samples(book))
    desk.freeze("normal")
    desk.schedule(release(book))
    return book,desk.publish("old")
