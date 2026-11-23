"""Native geometry and application checks for bounded, same-family cell resizing."""

RESIZE_GEOMETRY = r"""
def resize_geometry(record, block):
    instance = block.findInst(record["driver"]["pin"].rsplit("/", 1)[0])
    master = instance.getMaster()
    x, y = instance.getLocation()
    box = instance.getBBox()
    result = {"cell": master.getName(), "location_dbu": [x, y], "orient": str(instance.getOrient()),
              "width": master.getWidth(), "height": master.getHeight(), "replacements": []}
    family, _, strength = master.getName().rpartition("_")
    if (not family.startswith("sky130_fd_sc_hd__") or not strength.isdigit() or master.isSequential()
        or instance.isFixed() or instance.isDoNotTouch() or not instance.isPlaced()
        or any(term.getNet() is not None and term.getNet().isDoNotTouch() for term in instance.getITerms())
        or result["orient"] not in {"R0", "MX"} or [box.xMin(), box.yMin()] != [x, y]):
        return result
    rows = [row for row in block.getRows() if list(row.getOrigin())[1] == y
            and row.getSite().getHeight() == master.getHeight() and str(row.getOrient()) == result["orient"]
            and row.getOrigin()[0] <= x and x + master.getWidth() <= row.getOrigin()[0] + row.getSiteCount() * row.getSpacing()
            and row.getSpacing() == row.getSite().getWidth() and (x - row.getOrigin()[0]) % row.getSpacing() == 0]
    if len(rows) != 1:
        return result
    row = rows[0]
    right = row.getOrigin()[0] + row.getSiteCount() * row.getSpacing()
    obstacles = [other.getBBox() for other in block.getInsts() if other != instance
                 and re.fullmatch(r"sky130_fd_sc_hd__fill_(1|2|4|8)", other.getMaster().getName()) is None]
    obstacles.extend(item.getBBox() for item in block.getBlockages())
    for obstacle in obstacles:
        if obstacle.yMin() < y + master.getHeight() and obstacle.yMax() > y and obstacle.xMax() > x:
            right = min(right, obstacle.xMin())
    def pins(cell):
        return {term.getName(): (str(term.getIoType()), str(term.getSigType())) for term in cell.getMTerms()}
    for library in block.getDb().getLibs():
        for candidate in library.getMasters():
            name = candidate.getName()
            base, _, drive = name.rpartition("_")
            if (base == family and drive.isdigit() and int(drive) > int(strength)
                and candidate.getHeight() == master.getHeight() and candidate.getWidth() <= right - x
                and candidate.getWidth() % row.getSpacing() == 0 and pins(candidate) == pins(master)):
                result["replacements"].append({"cell": name, "width": candidate.getWidth(), "height": candidate.getHeight()})
    result["replacements"].sort(key=lambda cell: (int(cell["cell"].rsplit("_", 1)[1]), cell["cell"]))
    return result
"""


RESIZE_APPLY = r"""
import json
import re
import odb

with open("buffer-plan.json") as stream:
    plan = json.load(stream)["candidate"]
db = odb.dbDatabase.create()
odb.read_db(db, "buffer-input.odb")
block = db.getChip().getBlock()
def state(instance):
    box = instance.getBBox()
    return {"cell": instance.getMaster().getName(), "bbox": [box.xMin(), box.yMin(), box.xMax(), box.yMax()],
            "orient": str(instance.getOrient()),
            "connections": {term.getMTerm().getName(): term.getNet().getName() if term.getNet() else None
                            for term in instance.getITerms()}}
def pins(master):
    return {term.getName(): (str(term.getIoType()), str(term.getSigType())) for term in master.getMTerms()}
before = {instance.getName(): state(instance) for instance in block.getInsts()}
removed, changed, resized = set(), set(), {}
for replacement in plan["replacements"]:
    name, port = replacement["driver"].rsplit("/", 1)
    instance = block.findInst(name)
    old = instance.getMaster() if instance else None
    master = db.findMaster(replacement["cell"])
    if (old is None or old.getName() != replacement["old_cell"] or master is None
        or old.isSequential() or instance.isFixed() or instance.isDoNotTouch() or not instance.isPlaced()
        or old.getName().rpartition("_")[0] != master.getName().rpartition("_")[0]
        or int(master.getName().rsplit("_", 1)[1]) <= int(old.getName().rsplit("_", 1)[1])
        or pins(master) != pins(old) or master.getHeight() != old.getHeight()
        or master.getWidth() != replacement["width_dbu"] or master.getHeight() != replacement["height_dbu"]):
        raise ValueError("unsupported or stale cell replacement")
    x, y = instance.getLocation()
    if [x, y] != replacement["location_dbu"] or str(instance.getOrient()) != replacement["orient"]:
        raise ValueError("replacement moved from its verified site")
    net = block.findNet(replacement["net"])
    actual = {term.getInst().getName() + "/" + term.getMTerm().getName() for term in net.getITerms()} if net else set()
    if (net is None or str(net.getSigType()) != "SIGNAL" or list(net.getBTerms())
        or actual != {replacement["driver"], *replacement["sinks"]}
        or instance.findITerm(port).getNet() != net):
        raise ValueError("replacement changed its signal connectivity")
    for other in list(block.getInsts()):
        if other == instance:
            continue
        box = other.getBBox()
        if box.xMin() < x + master.getWidth() and box.xMax() > x and box.yMin() < y + master.getHeight() and box.yMax() > y:
            if re.fullmatch(r"sky130_fd_sc_hd__fill_(1|2|4|8)", other.getMaster().getName()) is None:
                raise ValueError("replacement overlaps a non-filler instance")
            removed.add(other.getName())
            odb.dbInst_destroy(other)
    for term in instance.getITerms():
        connected = term.getNet()
        if str(term.getMTerm().getSigType()) == "SIGNAL":
            if connected is None or str(connected.getSigType()) != "SIGNAL" or connected.isDoNotTouch():
                raise ValueError("replacement touches an unsupported signal net")
            changed.add(connected.getName())
    if not instance.swapMaster(master):
        raise ValueError("native cell replacement failed")
    expected = {**before[name], "cell": replacement["cell"], "bbox": [x, y, x + master.getWidth(), y + master.getHeight()]}
    if state(instance) != expected:
        raise ValueError("replacement changed connections, orientation or location")
    resized[name] = expected
for name, original in before.items():
    if name not in removed and state(block.findInst(name)) != resized.get(name, original):
        raise ValueError("replacement changed an unrelated instance")
if {instance.getName() for instance in block.getInsts()} != set(before) - removed:
    raise ValueError("unexpected replacement instance delta")
for name in changed:
    wire = block.findNet(name).getWire()
    if wire is not None:
        odb.dbWire_destroy(wire)
odb.write_db(db, "buffer-source.odb")
with open("buffer-delta.json", "w") as stream:
    json.dump({"status": "passed", "resized": sorted(resized), "removed_fillers": sorted(removed),
               "changed_signal_nets": sorted(changed), "preserved_instances": len(before) - len(removed)}, stream)
"""
