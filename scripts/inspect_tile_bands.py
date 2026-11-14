from osgeo import gdal
import numpy as np

ds = gdal.Open('scratch/Ganga_2022_Tiles/tile_001_0km_to_25km.tif')
print('Raster shape:', ds.RasterXSize, ds.RasterYSize, 'Bands:', ds.RasterCount)
for b in range(1, ds.RasterCount + 1):
    band = ds.GetRasterBand(b)
    arr = band.ReadAsArray()
    u = np.unique(arr)
    u_str = str(u[:15]) if len(u) < 30 else "continuous"
    print(f'Band {b}: min={np.nanmin(arr):.4f}, max={np.nanmax(arr):.4f}, mean={np.nanmean(arr):.4f}, unique={u_str}')
