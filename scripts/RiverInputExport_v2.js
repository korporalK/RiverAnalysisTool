// ===== River input export v2: any river, any year =====
// Per year: Sentinel-2 water / vegetation / bare masks + indices, Dynamic World label,
// valid-observation count. Once per AOI: DEM, slope, height above nearest drainage.
// Nothing here is river-specific. Thresholds are computed per AOI and logged
// (raw and used values), clamped by wide safety rails only.
//
// BATCH TASK RUNNER (Run in browser developer console to start all export tasks automatically):
//   $$('.run-button').forEach(btn => btn.click());
//   setTimeout(() => { $$('.modal-dialog .ok-button, .modal-dialog button[type="submit"]').forEach(b => b.click()); }, 1000);

// ---- 1. USER SETTINGS ----
var label = 'patna_test';                                       // short name used in file names
var aoi = ee.Geometry.Rectangle([84.95, 25.45, 85.55, 25.80]);  // REPLACE: draw a polygon or buffer a centerline
// var aoi = ee.FeatureCollection('users/YOURNAME/centerline').geometry().buffer(5000);
var years = [2022];                                             // e.g. [2019, 2021, 2023]
var seasonStart = '10-15';                                      // MM-DD; same window every year (low-flow, low-cloud)
var seasonEnd   = '11-30';                                      // if end < start the window crosses the new year
var maxCloudPct = 60;                                           // scene-level pre-filter
var scale = 10;                                                 // metres (Sentinel-2)
var mndwiThresholdOverride = null;                              // null = adaptive; or set a number
var ndviThresholdOverride  = null;                              // null = adaptive; or set a number
var railMNDWI = [-0.25, 0.25];                                  // safety rails only (raw value is logged)
var railNDVI  = [0.10, 0.45];
var seedRadiusM = 250;                                          // sampling window around Dynamic World water
var includeRawBands = false;                                    // true adds B2,B3,B4,B8,B11 (bigger files)
var driveFolder = 'river_inputs';

// ---- 2. HELPERS ----
var c = aoi.centroid(1).coordinates().getInfo();
var zone = Math.floor((c[0] + 180) / 6) + 1;
var exportCrs = 'EPSG:' + ((c[1] >= 0 ? 32600 : 32700) + zone);   // local UTM for the AOI centre
print('Export CRS:', exportCrs);
Map.centerObject(aoi, 10);

function maskS2(img) {                           // drop defective, shadow, cloud, cirrus, snow/ice
  var scl = img.select('SCL');
  var bad = scl.eq(1).or(scl.eq(3)).or(scl.eq(8)).or(scl.eq(9)).or(scl.eq(10)).or(scl.eq(11));
  return img.updateMask(bad.not());
}

function otsu(histogram) {                       // standard Otsu threshold from an ee histogram
  histogram = ee.Dictionary(histogram);
  var counts = ee.Array(histogram.get('histogram'));
  var means = ee.Array(histogram.get('bucketMeans'));
  var size = means.length().get([0]);
  var total = counts.reduce(ee.Reducer.sum(), [0]).get([0]);
  var sum = means.multiply(counts).reduce(ee.Reducer.sum(), [0]).get([0]);
  var mean = sum.divide(total);
  var bss = ee.List.sequence(1, size).map(function(i) {
    var aCounts = counts.slice(0, 0, i);
    var aCount = aCounts.reduce(ee.Reducer.sum(), [0]).get([0]);
    var aMean = means.slice(0, 0, i).multiply(aCounts)
        .reduce(ee.Reducer.sum(), [0]).get([0]).divide(aCount);
    var bCount = total.subtract(aCount);
    var bMean = sum.subtract(aCount.multiply(aMean)).divide(bCount);
    return aCount.multiply(aMean.subtract(mean).pow(2))
        .add(bCount.multiply(bMean.subtract(mean).pow(2)));
  });
  return means.sort(bss).get([-1]);
}

function histThreshold(img, band) {
  var h = img.reduceRegion({reducer: ee.Reducer.histogram(255, 0.01), geometry: aoi,
                            scale: 30, maxPixels: 1e10, bestEffort: true}).get(band);
  return ee.Number(otsu(h));
}

// Otsu on a sample around known water (balanced water/land); falls back to the whole AOI
function seededThreshold(img, band, seedMask) {
  var cnt = ee.Dictionary(seedMask.rename('s').reduceRegion({
      reducer: ee.Reducer.sum(), geometry: aoi, scale: 30, maxPixels: 1e10, bestEffort: true}));
  var n = ee.Number(cnt.get('s', 0));
  return ee.Number(ee.Algorithms.If(n.gt(200),
      histThreshold(img.updateMask(seedMask), band),
      histThreshold(img, band)));
}

function windowFor(year) {
  var endYear = (seasonEnd < seasonStart) ? year + 1 : year;
  return [year + '-' + seasonStart, endYear + '-' + seasonEnd];
}

// ---- 3. PER-YEAR PRODUCT ----
function buildYear(year) {
  var w = windowFor(year);
  var coll = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
      .filterBounds(aoi).filterDate(w[0], w[1])
      .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', maxCloudPct))
      .map(maskS2);
  var nScenes = coll.size();
  var nScenesClient = nScenes.getInfo();
  print(year + ': scenes', nScenesClient);
  if (nScenesClient === 0) {
    print('No usable Sentinel-2 scenes for ' + year + '. Widen the season window or raise maxCloudPct.');
    return;
  }
  var nObs = coll.select('B3').count().rename('n_obs');          // 0 = no data
  var med = coll.select(['B2', 'B3', 'B4', 'B8', 'B11']).median().divide(10000);

  var mndwi = med.normalizedDifference(['B3', 'B11']).rename('MNDWI');
  var ndvi  = med.normalizedDifference(['B8', 'B4']).rename('NDVI');
  var bsi = med.expression('((SW + R) - (NIR + B)) / ((SW + R) + (NIR + B))', {
      SW: med.select('B11'), R: med.select('B4'), NIR: med.select('B8'), B: med.select('B2')
  }).rename('BSI');

  var dwAll = ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1')
      .filterBounds(aoi).filterDate(w[0], w[1]).select('label').mode().rename('dw_label');
  var seed = dwAll.eq(0).focal_max({radius: seedRadiusM, units: 'meters'});

  var tWraw = (mndwiThresholdOverride !== null) ? ee.Number(mndwiThresholdOverride)
                                                : seededThreshold(mndwi, 'MNDWI', seed);
  var tW = tWraw.max(railMNDWI[0]).min(railMNDWI[1]);
  var water = mndwi.gt(tW).rename('water');

  var tVraw = (ndviThresholdOverride !== null) ? ee.Number(ndviThresholdOverride)
                                               : histThreshold(ndvi.updateMask(water.not()), 'NDVI');
  var tV = tVraw.max(railNDVI[0]).min(railNDVI[1]);
  var veg = ndvi.gt(tV).and(water.not()).rename('veg');

  var built = dwAll.eq(7).rename('built');
  var dwBare = dwAll.eq(6).rename('dw_bare');
  var bare = water.not().and(veg.not()).and(built.not()).rename('bare');

  var out = ee.Image.cat([
      mndwi.multiply(10000), ndvi.multiply(10000), bsi.multiply(10000),   // x10000 -> Int16
      water, veg, bare, built, dwBare, dwAll, nObs
  ]).unmask(0).toInt16();
  if (includeRawBands) { out = out.addBands(med.multiply(10000).toInt16()); }
  out = out.clip(aoi);

  var meta = ee.Feature(null, {
      label: label, year: year, window_start: w[0], window_end: w[1], n_scenes: nScenes,
      mndwi_threshold_raw: tWraw, mndwi_threshold_used: tW,
      ndvi_threshold_raw: tVraw, ndvi_threshold_used: tV,
      rail_mndwi: railMNDWI.join(','), rail_ndvi: railNDVI.join(','),
      crs: exportCrs, scale_m: scale,
      s2: 'COPERNICUS/S2_SR_HARMONIZED', dw: 'GOOGLE/DYNAMICWORLD/V1',
      note: 'MNDWI,NDVI,BSI x10000; dw_label 0 water 1 trees 2 grass 3 flooded veg 4 crops 5 shrub 6 bare 7 built 8 snow; 0 in n_obs = no data'
  });

  Export.image.toDrive({image: out, description: label + '_' + year + '_masks', folder: driveFolder,
      region: aoi, scale: scale, crs: exportCrs, maxPixels: 1e13, fileFormat: 'GeoTIFF'});
  Export.table.toDrive({collection: ee.FeatureCollection([meta]), description: label + '_' + year + '_config',
      folder: driveFolder, fileFormat: 'CSV'});

  Map.addLayer(med.select(['B4', 'B3', 'B2']), {min: 0.02, max: 0.3}, year + ' RGB', false);
  Map.addLayer(water.selfMask(), {palette: ['0000ff']}, year + ' water', false);
  Map.addLayer(veg.selfMask(), {palette: ['00aa00']}, year + ' vegetation', false);
  Map.addLayer(bare.selfMask(), {palette: ['e0c060']}, year + ' bare (not water/veg/built)', false);
  Map.addLayer(dwBare.selfMask(), {palette: ['ff8800']}, year + ' Dynamic World bare', false);
  print(year + ': MNDWI raw', tWraw, 'used', tW, '| NDVI raw', tVraw, 'used', tV);
}
years.forEach(buildYear);

// ---- 4. STATIC TERRAIN (once per AOI) ----
var demCol = ee.ImageCollection('COPERNICUS/DEM/GLO30').filterBounds(aoi).select('DEM');
var dem = demCol.mosaic().setDefaultProjection(demCol.first().projection());
var slope = ee.Terrain.slope(dem).rename('slope_deg');
var hand = ee.Image('MERIT/Hydro/v1_0_1').select('hnd').rename('hand_m');   // ~90 m, resampled
var demOut = ee.Image.cat([dem.rename('elev_m'), slope, hand]).toFloat().clip(aoi);
Export.image.toDrive({image: demOut, description: label + '_dem', folder: driveFolder,
    region: aoi, scale: 30, crs: exportCrs, maxPixels: 1e13, fileFormat: 'GeoTIFF'});
