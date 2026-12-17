---
id: litvis
follows: territory_data
elm:
  dependencies:
    gicentre/elm-vegalite: latest
    elm/json: latest
---

<!-- Territory map: each quarter-finalist's share of Europe's land = its chance of winning the 2024/25 Champions League.
     Data built by scripts/build_territories.py into data/, then embedded in territory_data.md by
     scripts/embed_data.py (VS Code litvis interactive charts cannot load local files). -->

^^^elm {v=territoryMap interactive}^^^

```elm {l=hidden}
teams : List String
teams =
    [ "PSG", "Inter", "Arsenal", "Barcelona", "Real Madrid", "Bayern Munich", "Dortmund", "Aston Villa" ]


teamColours : List String
teamColours =
    [ "#0055A4", "#111111", "#EF0107", "#A50044", "#6A3D9A", "#F28E2B", "#FDE100", "#95BFE5" ]


mapWidth : Float
mapWidth =
    620


territoryMap : Spec
territoryMap =
    let
        cfg =
            configure
                << configuration (coView [ vicoStroke Nothing ])

        ps =
            params
                << param "frame"
                    [ paValue (num 0)
                    , paBind (ipRange [ inMin 0, inMax 108, inStep 1, inName "Time step " ])
                    ]

        -- The data are embedded as strings (see territory_data.md); Vega-Lite parses them
        embedded text fmt =
            dataFromJson (Json.Encode.string text) fmt

        thisFrame =
            transform << filter (fiExpr "datum.frame == frame")

        -- Club territories for the selected time step
        territoryEnc =
            encoding
                << color
                    [ mName "properties.team"
                    , mNominal
                    , mScale [ scDomain (doStrs teams), scRange (raStrs teamColours) ]
                    , mLegend [ leTitle "", leOrient loRight ]
                    ]
                << tooltips
                    [ [ tName "properties.team", tTitle "Club" ]
                    , [ tName "properties.prob", tQuant, tFormat ".1%", tTitle "Win probability" ]
                    ]

        territorySpec =
            asSpec
                [ embedded territoriesTopo [ topojsonFeature "territories" ]
                , transform (filter (fiExpr "datum.properties.frame == frame") [])
                , territoryEnc []
                , geoshape [ maStroke "white", maStrokeWidth 0.8 ]
                ]

        -- Country borders drawn faintly over the territories
        bordersSpec =
            asSpec
                [ embedded landGeo [ jsonProperty "features" ]
                , geoshape [ maFilled False, maStroke "white", maStrokeWidth 0.4, maStrokeOpacity 0.6 ]
                ]

        -- Home city of each club still in the competition
        cityEnc =
            encoding
                << position Longitude [ pName "x", pQuant ]
                << position Latitude [ pName "y", pQuant ]

        citySpec =
            asSpec
                [ embedded clubProbsCsv [ csv ]
                , thisFrame []
                , cityEnc []
                , circle [ maSize 40, maFill "white", maStroke "#333", maStrokeWidth 1, maOpacity 1 ]
                ]

        labelTrans =
            transform
                << filter (fiExpr "datum.frame == frame")
                << calculateAs "datum.team + ' ' + format(datum.prob, '.0%')" "label"

        labelEnc =
            cityEnc << text [ tName "label", tNominal ]

        -- White halo under the label text, then the text itself
        haloSpec =
            asSpec
                [ embedded clubProbsCsv [ csv ]
                , labelTrans []
                , labelEnc []
                , textMark [ maDy -10, maFontSize 11, maFontWeight fwBold, maStroke "white", maStrokeWidth 3, maStrokeOpacity 0.8 ]
                ]

        labelSpec =
            asSpec
                [ embedded clubProbsCsv [ csv ]
                , labelTrans []
                , labelEnc []
                , textMark [ maDy -10, maFontSize 11, maFontWeight fwBold ]
                ]

        -- Date and latest results for the selected time step
        dateSpec =
            asSpec
                [ embedded framesCsv [ csv ]
                , thisFrame []
                , encoding (text [ tName "date", tNominal ] [])
                , textMark [ maAlign haRight, maBaseline vaTop, maX (mapWidth - 5), maY 4, maFontSize 14, maFontWeight fwBold ]
                ]

        captionSpec =
            asSpec
                [ embedded framesCsv [ csv ]
                , transform
                    (filter (fiExpr "datum.frame == frame")
                        (calculateAs "datum.stage + (datum.scores ? ': ' + datum.scores : '')" "caption" [])
                    )
                , encoding (text [ tName "caption", tNominal ] [])
                , textMark [ maAlign haRight, maBaseline vaTop, maX (mapWidth - 5), maY 24, maFontSize 11 ]
                ]
    in
    toVegaLite
        [ cfg []
        , ps []
        , width mapWidth
        , height 560
        , projection [ prType identityProjection, prReflectY True ]
        , layer [ territorySpec, bordersSpec, citySpec, haloSpec, labelSpec, dateSpec, captionSpec ]
        ]
```
