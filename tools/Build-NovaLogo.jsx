// Run in After Effects. Builds a new composition from the same sprite Nova uses.
(function () {
    var root = File($.fileName).parent.parent;
    var art = File(root.fsName + "/assets/nova-orb-body.png");
    var output = File(root.fsName + "/assets/Nova Logo.aep");
    if (app.project.file || app.project.numItems) {
        alert("Open a blank After Effects project before building the Nova logo.");
        return;
    }
    app.beginUndoGroup("Build Nova logo");
    try {
        var stage = app.project.items.addComp("Nova Logo", 640, 360, 1, 6, 30);
        stage.layers.addSolid([10/255, 13/255, 26/255], "Ink", 640, 360, 1);
        var face = app.project.items.addComp("Orb", 200, 200, 1, 6, 30);
        face.layers.add(app.project.importFile(new ImportOptions(art)));
        var blink = "var t=time%6; var d=Math.min(Math.abs(t-1.28),Math.abs(t-3.90),Math.abs(t-4.29)); [100,linear(Math.min(d,0.10),0,0.10,12,100)];";
        function eye(name, x) {
            var layer = face.layers.addShape();
            layer.name = name;
            var contents = layer.property("ADBE Root Vectors Group");
            var shape = contents.addProperty("ADBE Vector Shape - Rect");
            shape.property("ADBE Vector Rect Size").setValue([14, 22]);
            shape.property("ADBE Vector Rect Roundness").setValue(7);
            contents.addProperty("ADBE Vector Graphic - Fill").property("ADBE Vector Fill Color").setValue([0.98, 0.96, 1]);
            var transform = layer.property("ADBE Transform Group");
            transform.property("ADBE Position").expression = "[" + x + "+4*Math.sin(time*Math.PI/3),81+2*Math.sin(time*Math.PI*2/3)]";
            transform.property("ADBE Scale").expression = blink;
        }
        eye("Left eye", 77);
        eye("Right eye", 123);
        var orb = stage.layers.add(face);
        orb.name = "Orb - drift and hit reaction";
        var position = orb.property("ADBE Transform Group").property("ADBE Position");
        position.expression = [
            "var p=time-2.6;",
            "var hit=p<0 ? 0 : 22*Math.exp(-7*p)*Math.sin(26*p);",
            "[320+4*Math.sin(time*Math.PI/3)+hit,180+3*Math.sin(time*Math.PI*2/3)]"
        ].join("\n");
        var queue = app.project.renderQueue.items.add(stage);
        var mp4 = queue.outputModule(1);
        try {
            mp4.applyTemplate("H.264 - Match Render Settings - 15 Mbps");
            mp4.file = File(root.fsName + "/assets/Nova Logo.mp4");
        } catch (templateError) {
            mp4.file = File(root.fsName + "/assets/Nova Logo.mov");
        }
        app.project.save(output);
        stage.openInViewer();
        app.project.renderQueue.render();
    } catch (error) {
        alert("Nova logo: " + error.toString());
    } finally {
        app.endUndoGroup();
    }
}());
