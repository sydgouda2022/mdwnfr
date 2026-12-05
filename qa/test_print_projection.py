import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import word
from mdwnfr.printing import print_plan


def fixture(direction="rtl"):
    def column(x,w,ident,kind="word"):
        item={"id":ident,"type":kind,"x":x,"y":15,"height":10}
        if kind!="word":
            item["width_mm"]=w
        return {"x":x,"width":w,"placements":[item]}
    return {"surface":"papyrus","direction":direction,"pages":[
        {"index":0,"width":600,"height":300,"dividers":[],
         "columns":[column(x,20,str(x)) for x in range(20,580,20)]
                   +[column(180,140,"art","clipart")]}]}


class PrintProjectionTests(unittest.TestCase):
    def test_complete_projection_preserves_source_and_all_objects(self):
        for direction in ("rtl","ltr"):
            source=fixture(direction)
            before=deepcopy(source)
            plan=print_plan(source,"A4","landscape")
            self.assertEqual(source,before)
            self.assertAlmostEqual(plan["scale"],190/300)
            self.assertGreater(len(plan["sheets"]),1)
            items=[i for s in plan["sheets"] for c in s["page"]["columns"] for i in c["placements"]]
            self.assertCountEqual([i["id"] for i in items],
                                  [i["id"] for c in source["pages"][0]["columns"] for i in c["placements"]])
            for sheet in plan["sheets"]:
                self.assertLessEqual(sheet["page"]["width"]*plan["scale"],277.0001)
                for c in sheet["page"]["columns"]:
                    self.assertGreaterEqual(c["x"],-0.0001)
                    self.assertLessEqual(c["x"]+c["width"],sheet["page"]["width"]+0.0001)

    def test_large_unsplittable_art_scales_everything_uniformly(self):
        source=fixture()
        source["pages"][0]["columns"].append(
            {"x":0,"width":600,"placements":[{"id":"large","type":"image","x":0,
                                              "width_mm":600,"y":0,"height":100}]})
        result=print_plan(source,"A4","portrait")
        self.assertAlmostEqual(result["scale"],190/600)
        self.assertEqual(len(result["sheets"]),1)

    def test_print_rpc_does_not_change_document(self):
        doc=handle({"method":"new"})["document"]
        doc["items"]=[word(["𓅓","𓏏"])]
        before=deepcopy(doc)
        result=handle({"method":"print_layout","document":doc,"paper":"A3","orientation":"portrait"})["print"]
        self.assertEqual(doc,before)
        self.assertEqual(result["sheet_width_mm"],297)
        self.assertTrue(result["sheets"])

    def test_rejects_unsupported_paper(self):
        with self.assertRaises(ValueError):
            print_plan(fixture(),"A0")
