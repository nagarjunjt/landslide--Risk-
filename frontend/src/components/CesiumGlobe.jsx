import { useEffect, useRef } from 'react';
import * as Cesium from 'cesium';
import 'cesium/Build/Cesium/Widgets/widgets.css';
import { buildRiskSurfaceDataUrl, TerrariumTerrainProvider } from '../utils/cesiumTerrain';

function computeObliqueStudyAreaView(studyArea) {
  if (!studyArea?.bbox) return null;
  const { minLat, maxLat, minLng, maxLng } = studyArea.bbox;
  const cLat = studyArea.centroid?.[0] ?? (minLat + maxLat) / 2;
  const cLng = studyArea.centroid?.[1] ?? (minLng + maxLng) / 2;

  const latSpan = Math.max(0.05, maxLat - minLat);
  const lngSpan = Math.max(0.05, maxLng - minLng);
  const diagDeg = Math.hypot(latSpan, lngSpan);

  // India-wide view vs regional district study area
  if (studyArea.id === 'india' || diagDeg > 12) {
    return {
      destination: Cesium.Cartesian3.fromDegrees(cLng, Math.max(-5, cLat - 14.0), 3400000),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-52),
        roll: 0,
      },
    };
  }

  // Dramatic Apple-Maps-style oblique 3D terrain flyover
  const spanMeters = diagDeg * 111320;
  const heightMeters = Math.max(6500, Math.min(55000, spanMeters * 0.34));
  const southOffsetDeg = Math.max(0.08, latSpan * 0.65);

  return {
    destination: Cesium.Cartesian3.fromDegrees(cLng, cLat - southOffsetDeg, heightMeters),
    orientation: {
      heading: Cesium.Math.toRadians(12),
      pitch: Cesium.Math.toRadians(-22),
      roll: 0,
    },
  };
}

export default function CesiumGlobe({
  studyArea,
  indiaBoundary,
  dynamicSnapshot,
  scenarioCells = null,
  layerMode = 'dynamic', // 'static' | 'dynamic' | 'rainfall' | 'soil'
  showRiskLayer = true,
  layerOpacity = 0.62,
  terrainEnabled = true,
  terrainExaggeration = 2.0,
  showGridLines = false,
  showReferenceLayer = true,
  riskZonePolygons = null,
  roadFeatures = [],
  runoutSimulation = null,
  showIndiaOutline = true,
  showBoundary = true,
  showWeatherSamples = true,
  selectedCellId = null,
  highlightedCellIds = [],
  flyToTarget = null, // { lat, lng, heightMeters, seq }
  syncedCamera = null,
  onCameraChange = null,
  onSelectCell = null,
  onTerrainStatus = null,
}) {
  const containerRef = useRef(null);
  const viewerRef = useRef(null);
  const sourcesRef = useRef({ overlays: null, grid: null });
  const riskLayerRef = useRef(null);
  const refLayersRef = useRef({ roads: null, labels: null });
  const terrainProviderRef = useRef(null);
  const studyAreaRef = useRef(studyArea);
  const applyingSyncRef = useRef(false);

  const onSelectCellRef = useRef(onSelectCell);
  const onTerrainStatusRef = useRef(onTerrainStatus);
  const onCameraChangeRef = useRef(onCameraChange);

  studyAreaRef.current = studyArea;
  onSelectCellRef.current = onSelectCell;
  onTerrainStatusRef.current = onTerrainStatus;
  onCameraChangeRef.current = onCameraChange;

  // 1. Initialize Cesium Viewer ONCE with natural satellite base imagery & terrain lighting
  useEffect(() => {
    if (!containerRef.current || viewerRef.current) return;

    const ionToken = import.meta.env.VITE_CESIUM_ION_TOKEN?.trim();
    if (ionToken) {
      Cesium.Ion.defaultAccessToken = ionToken;
    }

    const viewer = new Cesium.Viewer(containerRef.current, {
      animation: false,
      timeline: false,
      baseLayerPicker: false,
      geocoder: false,
      homeButton: false,
      sceneModePicker: true,
      navigationHelpButton: false,
      fullscreenButton: false,
      infoBox: false,
      selectionIndicator: false,
      baseLayer: false,
      shadows: false,
    });

    // Natural satellite terrain imagery base layer
    const satProvider = new Cesium.UrlTemplateImageryProvider({
      url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      credit: new Cesium.Credit('Esri World Imagery'),
      maximumLevel: 16,
    });
    satProvider.errorEvent.addEventListener(() => {
      // Non-fatal tile fetch error
    });
    viewer.imageryLayers.addImageryProvider(satProvider);

    // GIS reference roads, rivers & place labels (Esri World Topo Map, CORS-safe, watermark-free)
    const labelsProvider = new Cesium.UrlTemplateImageryProvider({
      url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}',
      credit: new Cesium.Credit('Esri World Topographic Map'),
      maximumLevel: 15,
    });
    labelsProvider.errorEvent.addEventListener(() => {
      // Non-fatal tile fetch error
    });
    const labelsLayer = viewer.imageryLayers.addImageryProvider(labelsProvider);
    labelsLayer.alpha = 0.50;
    labelsLayer.show = showReferenceLayer;
    refLayersRef.current = { roads: null, labels: labelsLayer };

    viewer.scene.globe.depthTestAgainstTerrain = true;
    viewer.scene.globe.enableLighting = true;
    viewer.clock.currentTime = Cesium.JulianDate.fromDate(new Date('2026-06-15T09:30:00Z'));
    viewer.scene.globe.showGroundAtmosphere = true;
    viewer.scene.skyAtmosphere.show = true;
    viewer.scene.backgroundColor = Cesium.Color.fromCssColorString('#0b1117');
    viewer.scene.verticalExaggeration = terrainExaggeration;

    const overlaysDs = new Cesium.CustomDataSource('georisk-overlays');
    const gridDs = new Cesium.CustomDataSource('georisk-grid');
    viewer.dataSources.add(overlaysDs);
    viewer.dataSources.add(gridDs);
    sourcesRef.current = { overlays: overlaysDs, grid: gridDs };

    // Camera sync listener
    viewer.camera.percentageChanged = 0.01;
    const removeCamListener = viewer.camera.changed.addEventListener(() => {
      if (applyingSyncRef.current || !onCameraChangeRef.current) return;
      onCameraChangeRef.current({
        position: Cesium.Cartesian3.clone(viewer.camera.position),
        heading: viewer.camera.heading,
        pitch: viewer.camera.pitch,
        roll: viewer.camera.roll,
        ts: Date.now(),
      });
    });

    // Terrain-picking click handler for cell inspection
    const handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
    handler.setInputAction(async (movement) => {
      const area = studyAreaRef.current;
      if (!area?.demGrid) return;

      let cartesian = null;
      const ray = viewer.camera.getPickRay(movement.position);
      if (ray) {
        cartesian = viewer.scene.globe.pick(ray, viewer.scene);
      }
      if (!cartesian) {
        cartesian = viewer.camera.pickEllipsoid(movement.position, viewer.scene.globe.ellipsoid);
      }
      if (!cartesian) return;

      const carto = Cesium.Cartographic.fromCartesian(cartesian);
      const lat = Cesium.Math.toDegrees(carto.latitude);
      const lng = Cesium.Math.toDegrees(carto.longitude);

      // Match clicked coordinates against authoritative backend DEM grid cells
      const insideCells = area.demGrid.filter((c) => c.inside);
      let matched = insideCells.find((c) => {
        if (!c.bounds || c.bounds.length !== 2) return false;
        const [[sLat, wLng], [nLat, eLng]] = c.bounds;
        return lat >= sLat && lat <= nLat && lng >= wLng && lng <= eLng;
      });

      // If clicked near edge inside polygon, pick nearest inside cell within 1.5x cell radius
      if (!matched && insideCells.length > 0) {
        let bestDist = Infinity;
        insideCells.forEach((c) => {
          const d = Math.hypot(c.lat - lat, c.lng - lng);
          if (d < bestDist) {
            bestDist = d;
            matched = c;
          }
        });
        if (bestDist > 0.35) matched = null;
      }

      if (!matched) return;

      let terrainElev = Number.isFinite(carto.height) ? Math.round(carto.height) : null;
      if (
        terrainProviderRef.current &&
        !(terrainProviderRef.current instanceof Cesium.EllipsoidTerrainProvider)
      ) {
        try {
          const [sampled] = await Cesium.sampleTerrainMostDetailed(terrainProviderRef.current, [
            Cesium.Cartographic.fromDegrees(matched.lng, matched.lat),
          ]);
          if (sampled && Number.isFinite(sampled.height)) {
            terrainElev = Math.round(sampled.height);
          }
        } catch {
          // keep carto.height if available
        }
      }

      onSelectCellRef.current?.({ cellId: matched.id, terrainElev });
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK);

    viewerRef.current = viewer;

    return () => {
      removeCamListener();
      handler.destroy();
      if (!viewer.isDestroyed()) {
        viewer.destroy();
      }
      viewerRef.current = null;
      riskLayerRef.current = null;
      sourcesRef.current = { overlays: null, grid: null };
    };
  }, []);

  // 1b. Update vertical exaggeration cleanly
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    viewer.scene.verticalExaggeration = Math.max(1.0, Math.min(3.5, Number(terrainExaggeration) || 1.5));
  }, [terrainExaggeration]);

  // 1c. Configure terrain provider (Cesium World Terrain -> Terrarium Open DEM -> Ellipsoid unavailable)
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    const ionToken = import.meta.env.VITE_CESIUM_ION_TOKEN?.trim();
    let cancelled = false;

    (async () => {
      if (!terrainEnabled) {
        const ellip = new Cesium.EllipsoidTerrainProvider();
        viewer.terrainProvider = ellip;
        terrainProviderRef.current = ellip;
        onTerrainStatusRef.current?.({
          mode: 'ellipsoid',
          available: false,
          label: 'Terrain Disabled (Ellipsoid)',
        });
        return;
      }

      if (ionToken) {
        try {
          const terrain = await Cesium.createWorldTerrainAsync({
            requestVertexNormals: true,
          });
          if (!cancelled && !viewer.isDestroyed()) {
            viewer.terrainProvider = terrain;
            terrainProviderRef.current = terrain;
            onTerrainStatusRef.current?.({
              mode: 'cesium_world_terrain',
              available: true,
              label: 'Cesium World Terrain',
            });
          }
          return;
        } catch {
          // Fall through to open DEM terrain provider
        }
      }

      // Fallback: Open Terrarium 30m/90m DEM TerrainProvider (with project DEM grid tile fallback)
      try {
        const terrarium = new TerrariumTerrainProvider({
          demGrid: studyAreaRef.current?.demGrid || [],
          onTileSuccess: () => {
            if (!cancelled) {
              onTerrainStatusRef.current?.({
                mode: 'terrarium_dem',
                available: true,
                label: 'Open DEM Terrain (Terrarium 30m)',
              });
            }
          },
          onTileError: () => {
            if (!cancelled) {
              const hasLocalDem = (studyAreaRef.current?.demGrid || []).some((c) => Number.isFinite(c.elevM));
              onTerrainStatusRef.current?.({
                mode: hasLocalDem ? 'project_dem' : 'ellipsoid',
                available: hasLocalDem,
                label: hasLocalDem ? 'Project DEM Grid (Offline)' : 'Terrain Unavailable (Ellipsoid)',
              });
            }
          },
        });
        if (!cancelled && !viewer.isDestroyed()) {
          viewer.terrainProvider = terrarium;
          terrainProviderRef.current = terrarium;
          onTerrainStatusRef.current?.({
            mode: 'terrarium_dem',
            available: true,
            label: ionToken ? 'Open DEM Fallback (Terrarium 30m)' : 'Open DEM Terrain (Terrarium 30m)',
          });
        }
      } catch {
        if (!cancelled && !viewer.isDestroyed()) {
          const ellip = new Cesium.EllipsoidTerrainProvider();
          viewer.terrainProvider = ellip;
          terrainProviderRef.current = ellip;
          onTerrainStatusRef.current?.({
            mode: 'ellipsoid',
            available: false,
            label: 'Terrain Unavailable (Ellipsoid)',
          });
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [terrainEnabled]);

  // Keep Terrarium fallback DEM grid synced with current studyArea
  useEffect(() => {
    if (terrainProviderRef.current instanceof TerrariumTerrainProvider) {
      terrainProviderRef.current.setDemGrid(studyArea?.demGrid || []);
    }
  }, [studyArea?.id, studyArea?.demGrid]);

  // 2. Drape continuous risk surface over terrain as a georeferenced ImageryLayer
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;

    if (riskLayerRef.current) {
      viewer.imageryLayers.remove(riskLayerRef.current, true);
      riskLayerRef.current = null;
    }

    if (!showRiskLayer || !studyArea?.bbox) return;

    const dataUrl = buildRiskSurfaceDataUrl({
      studyArea,
      dynamicSnapshot,
      scenarioCells,
      layerMode,
    });
    if (!dataUrl) return;

    const { minLat, maxLat, minLng, maxLng } = studyArea.bbox;
    const rect = Cesium.Rectangle.fromDegrees(minLng, minLat, maxLng, maxLat);
    const provider = new Cesium.SingleTileImageryProvider({
      url: dataUrl,
      rectangle: rect,
      tileWidth: 320,
      tileHeight: 320,
    });

    const layer = viewer.imageryLayers.addImageryProvider(provider);
    layer.alpha = Math.max(0.15, Math.min(0.92, layerOpacity));
    riskLayerRef.current = layer;

    // Keep roads & place labels above the risk overlay
    if (refLayersRef.current.roads) viewer.imageryLayers.raiseToTop(refLayersRef.current.roads);
    if (refLayersRef.current.labels) viewer.imageryLayers.raiseToTop(refLayersRef.current.labels);
  }, [studyArea, dynamicSnapshot, scenarioCells, layerMode, showRiskLayer]);

  useEffect(() => {
    if (refLayersRef.current.roads) refLayersRef.current.roads.show = showReferenceLayer;
    if (refLayersRef.current.labels) refLayersRef.current.labels.show = showReferenceLayer;
  }, [showReferenceLayer]);

  // Update opacity without regenerating the raster canvas
  useEffect(() => {
    if (riskLayerRef.current) {
      riskLayerRef.current.alpha = Math.max(0.15, Math.min(0.92, layerOpacity));
    }
  }, [layerOpacity]);

  // 3. Render ground-clamped vector overlays (boundaries, optional thin grid, selected cell outline, weather pins)
  useEffect(() => {
    const viewer = viewerRef.current;
    const { overlays: overlaysDs, grid: gridDs } = sourcesRef.current;
    if (!viewer || viewer.isDestroyed() || !overlaysDs || !gridDs) return;

    overlaysDs.entities.removeAll();
    gridDs.entities.removeAll();

    if (showIndiaOutline && indiaBoundary?.coordinates) {
      const rings =
        indiaBoundary.type === 'MultiPolygon'
          ? indiaBoundary.coordinates.map((p) => p[0])
          : [indiaBoundary.coordinates[0]];
      rings.forEach((ring, idx) => {
        const positions = ring.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat));
        overlaysDs.entities.add({
          id: `india-outline-${idx}`,
          polyline: {
            positions,
            width: 1.5,
            material: Cesium.Color.fromCssColorString('#38bdf8').withAlpha(0.42),
            clampToGround: true,
          },
        });
      });
    }

    if (!studyArea) return;

    if (showBoundary && studyArea.geojson?.coordinates) {
      const g = studyArea.geojson;
      const polys =
        g.type === 'MultiPolygon' ? g.coordinates : g.type === 'Polygon' ? [g.coordinates] : [];
      polys.forEach((poly, idx) => {
        if (!poly[0]) return;
        const positions = poly[0].map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat));
        overlaysDs.entities.add({
          id: `sa-boundary-${idx}`,
          polyline: {
            positions,
            width: 2.2,
            material: Cesium.Color.fromCssColorString('#22d3ee').withAlpha(0.9),
            clampToGround: true,
          },
        });
      });
    }

    // Dissolved backend risk-zone boundary contours (preserving holes & islands)
    if (showRiskLayer && riskZonePolygons?.features?.length) {
      riskZonePolygons.features.forEach((feat, fIdx) => {
        const geom = feat?.geometry;
        const colorCss = feat?.properties?.color || '#eab308';
        if (!geom?.coordinates) return;
        const polys =
          geom.type === 'MultiPolygon' ? geom.coordinates : geom.type === 'Polygon' ? [geom.coordinates] : [];
        polys.forEach((poly, pIdx) => {
          poly.forEach((ring, rIdx) => {
            if (!ring || ring.length < 3) return;
            const positions = ring.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat));
            overlaysDs.entities.add({
              id: `rz-contour-${fIdx}-${pIdx}-${rIdx}`,
              polyline: {
                positions,
                width: 1.4,
                material: Cesium.Color.fromCssColorString(colorCss).withAlpha(0.75),
                clampToGround: true,
              },
            });
          });
        });
      });
    }

    // Optional thin grid lines (disabled by default) + selected/highlighted thin outlines
    const hiSet = new Set(highlightedCellIds || []);
    (studyArea.demGrid || [])
      .filter((c) => c.inside && c.bounds?.length === 2)
      .forEach((cell) => {
        const isSelected = selectedCellId === cell.id;
        const isHighlighted = hiSet.has(cell.id);
        if (!showGridLines && !isSelected && !isHighlighted) return;

        const [[sLat, wLng], [nLat, eLng]] = cell.bounds;
        const ring = [
          Cesium.Cartesian3.fromDegrees(wLng, sLat),
          Cesium.Cartesian3.fromDegrees(eLng, sLat),
          Cesium.Cartesian3.fromDegrees(eLng, nLat),
          Cesium.Cartesian3.fromDegrees(wLng, nLat),
          Cesium.Cartesian3.fromDegrees(wLng, sLat),
        ];

        gridDs.entities.add({
          id: `cell-outline-${cell.id}`,
          polyline: {
            positions: ring,
            width: isSelected ? 2.8 : isHighlighted ? 2.2 : 1.0,
            material: isSelected
              ? Cesium.Color.WHITE
              : isHighlighted
              ? Cesium.Color.CYAN
              : Cesium.Color.fromCssColorString('#e2e8f0').withAlpha(0.28),
            clampToGround: true,
          },
        });
      });

    // Terrain-clamped 3D vector roads (highlighted orange/red when inside High/Very High risk zones)
    if (showReferenceLayer && Array.isArray(roadFeatures) && roadFeatures.length > 0) {
      roadFeatures.slice(0, 180).forEach((rd, idx) => {
        if (!rd?.coordinates || rd.coordinates.length < 2) return;
        const isHigh = rd.riskClass === 'High' || rd.riskClass === 'Very High';
        const isMod = rd.riskClass === 'Moderate';
        const roadColor = isHigh
          ? Cesium.Color.fromCssColorString('#fb7185')
          : isMod
          ? Cesium.Color.fromCssColorString('#fbbf24')
          : Cesium.Color.fromCssColorString('#f8fafc').withAlpha(0.75);
        overlaysDs.entities.add({
          id: `road-3d-${idx}`,
          polyline: {
            positions: rd.coordinates.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat)),
            width: isHigh ? 3.2 : 2.0,
            material: roadColor,
            clampToGround: true,
          },
        });
      });
    }

    // Simulated 3D landslide initiation & downslope runout paths
    if (runoutSimulation?.runoutPaths?.length) {
      runoutSimulation.runoutPaths.forEach((rp, idx) => {
        if (!rp?.coordinates || rp.coordinates.length < 2) return;
        const positions = rp.coordinates.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat));
        overlaysDs.entities.add({
          id: `runout-path-${idx}`,
          polyline: {
            positions,
            width: 4.2,
            material: new Cesium.PolylineArrowMaterialProperty(
              Cesium.Color.fromCssColorString('#f43f5e')
            ),
            clampToGround: true,
          },
        });
        overlaysDs.entities.add({
          id: `runout-start-${idx}`,
          position: positions[0],
          point: {
            pixelSize: 9,
            color: Cesium.Color.fromCssColorString('#e11d48'),
            outlineColor: Cesium.Color.WHITE,
            outlineWidth: 2,
            heightReference: Cesium.HeightReference.CLAMP_TO_GROUND,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          },
        });
      });
    }

    const samples = dynamicSnapshot?.factors?.spatialSampling?.samples || [];
    if (showWeatherSamples && samples.length > 0) {
      samples.forEach((sp) => {
        overlaysDs.entities.add({
          id: `wx-sample-${sp.sampleId}`,
          position: Cesium.Cartesian3.fromDegrees(sp.lng, sp.lat),
          point: {
            pixelSize: 8,
            color: Cesium.Color.fromCssColorString('#38bdf8'),
            outlineColor: Cesium.Color.fromCssColorString('#0b1117'),
            outlineWidth: 2,
            heightReference: Cesium.HeightReference.CLAMP_TO_GROUND,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          },
          label: {
            text: `${sp.sampleId}: ${sp.rain24hMm != null ? `${sp.rain24hMm}mm` : 'N/A'}`,
            font: '600 11px Inter, sans-serif',
            fillColor: Cesium.Color.WHITE,
            outlineColor: Cesium.Color.BLACK,
            outlineWidth: 2,
            style: Cesium.LabelStyle.FILL_AND_OUTLINE,
            pixelOffset: new Cesium.Cartesian2(0, -16),
            heightReference: Cesium.HeightReference.CLAMP_TO_GROUND,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          },
        });
      });
    }
  }, [
    studyArea,
    indiaBoundary,
    dynamicSnapshot,
    showRiskLayer,
    riskZonePolygons,
    roadFeatures,
    runoutSimulation,
    showGridLines,
    showReferenceLayer,
    showIndiaOutline,
    showBoundary,
    showWeatherSamples,
    selectedCellId,
    highlightedCellIds,
  ]);

  // 4. Synchronized camera updates
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !syncedCamera) return;
    applyingSyncRef.current = true;
    try {
      viewer.camera.setView({
        destination: syncedCamera.position,
        orientation: {
          heading: syncedCamera.heading,
          pitch: syncedCamera.pitch,
          roll: syncedCamera.roll,
        },
      });
    } finally {
      setTimeout(() => {
        applyingSyncRef.current = false;
      }, 20);
    }
  }, [syncedCamera]);

  // 5. Fly camera on target or study area change (angled 3D terrain perspective)
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !flyToTarget) return;
    if (Number.isFinite(flyToTarget.lat) && Number.isFinite(flyToTarget.lng)) {
      const h = flyToTarget.heightMeters || 55000;
      const isIndiaWide = h > 500000;
      viewer.camera.flyTo({
        destination: Cesium.Cartesian3.fromDegrees(
          flyToTarget.lng,
          isIndiaWide ? flyToTarget.lat - 12.0 : flyToTarget.lat - 0.25,
          h
        ),
        orientation: {
          heading: Cesium.Math.toRadians(6),
          pitch: Cesium.Math.toRadians(isIndiaWide ? -52 : -32),
          roll: 0,
        },
        duration: 1.1,
      });
    }
  }, [flyToTarget]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !studyArea?.bbox) return;
    const view = computeObliqueStudyAreaView(studyArea);
    if (!view) return;
    viewer.camera.flyTo({
      destination: view.destination,
      orientation: view.orientation,
      duration: 1.1,
    });
  }, [studyArea?.id]);

  return <div ref={containerRef} className="w-full h-full min-h-[460px]" />;
}
