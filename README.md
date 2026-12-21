# OpenAgri Prediction Service

OpenAgri Prediction Service is a FastAPI service that provides Colorado potato beetle emergence predictions and related agricultural spatial data for Flanders.

It combines Google Earth Engine soil-temperature data, Open-Meteo forecasts, RMI growing-degree-day data, GBIF observations, and local parcel and administrative-boundary shapefiles. The service can return emergence dates, surrounding potato parcels, GeoJSON heatmaps, GeoTIFF raster output, and PNG time-series graphs.

## Requirements

- Python 3.11 or newer
- Git LFS, for the included spatial datasets
- A Google Earth Engine service account with Earth Engine access
- Parcel and administrative-unit shapefiles (see agricultural parcel data below)
- Internet access for Earth Engine, Open-Meteo, RMI, and GBIF

## Installation

### Python environment

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### Google Earth Engine credentials

1. Create a Google Cloud project and enable Google Earth Engine access.
2. Create a service account in Google Cloud Console.
3. Grant the service account the Earth Engine permissions required by your project.
4. Open **Manage keys** for the service account.
5. Add a JSON key and download the credentials file.
6. Store the JSON key outside source control.

Create a `.env` file in the repository root:

```dotenv
GOOGLE_EARTH_ENGINE_CREDENTIALS_JSON=D:\Code\openagri\predictionservice\credentials.json
GOOGLE_EARTH_ENGINE_CREDENTIALS_EMAIL=prediction-service@your-project.iam.gserviceaccount.com

PARCELS_FILE=lib\parcels\parcels_2024.shp
FLANDERS_MASK_FILE=lib\vlaanderen\Grensinfo.shp
SPATIAL_UNIT_SHAPEFILE=lib\administrative_units\LAU_Flanders.shp
```

Replace the credential path and email with values for your service account. The parcel and spatial-unit shapefiles are loaded at startup, so set their paths as shown. The Flanders mask is optional; without it, strict outside-Flanders masking is skipped.

Never commit the credentials JSON or `.env` file.

### Agricultural parcel data

The 2024 parcel dataset is included in the repository using Git LFS. After installing [Git LFS](https://git-lfs.com/), run the following from the repository root to ensure the spatial datasets are available:

```powershell
git lfs install
git lfs pull
```

To use parcel data for another year, download the dataset from the [Flemish data catalog](https://www.vlaanderen.be/datavindplaats/catalogus/landbouwgebruikspercelen-2024), changing the year in the URL. Keep the downloaded `.shp`, `.dbf`, `.shx`, `.prj` and other sidecar files together, and set `PARCELS_FILE` to the downloaded `.shp` file.

## Running locally

Activate the virtual environment and start the API:

```powershell
python src\main.py
```

The service listens on `http://localhost:8000`.

- Welcome endpoint: `http://localhost:8000/`
- Interactive API documentation: `http://localhost:8000/docs`
- OpenAPI schema: `http://localhost:8000/openapi.json`

## Running with Docker

Build the image from the repository root:

```powershell
docker build -t openagri-predictionservice .
```

Run the container with the credentials and environment variables:

```powershell
docker run --rm -p 8000:8000 `
  -v "C:\absolute\path\to\credentials.json:/run/secrets/gee.json:ro" `
  -e GOOGLE_EARTH_ENGINE_CREDENTIALS_JSON=/run/secrets/gee.json `
  -e GOOGLE_EARTH_ENGINE_CREDENTIALS_EMAIL=prediction-service@your-project.iam.gserviceaccount.com `
  -e PARCELS_FILE=/app/lib/parcels/parcels_2024.shp `
  -e FLANDERS_MASK_FILE=/app/lib/vlaanderen/Grensinfo.shp `
  -e SPATIAL_UNIT_SHAPEFILE=/app/lib/administrative_units/LAU_Flanders.shp `
  openagri-predictionservice
```

The container exposes port `8000`.

## Authentication

All endpoints except `/` require an `X-API-Key` header. The current development key is:

```text
testkey123
```

Example request:

```powershell
curl.exe "http://localhost:8000/api/v1/Leptinotarsa-decemlineata/emergence?latitude=50.98&longitude=3.78&radius=1000" `
  -H "X-API-Key: testkey123"
```

The `species` path value is included for API consistency; the current implementation uses the Colorado potato beetle engine.

## API usage

### Historic emergence

```text
GET /api/v1/{species}/emergence/historic
```

Query parameters:

- `latitude` (required): WGS84 latitude
- `longitude` (required): WGS84 longitude
- `year` (required): Year, for example `2024`
- `radius` (optional): Potato parcel search radius in meters, default `1000`

```powershell
curl.exe "http://localhost:8000/api/v1/Leptinotarsa-decemlineata/emergence/historic?latitude=50.98&longitude=3.78&year=2024&radius=1000" `
  -H "X-API-Key: testkey123"
```

### Future emergence

```text
GET /api/v1/{species}/emergence
```

Query parameters:

- `latitude` (required): WGS84 latitude
- `longitude` (required): WGS84 longitude
- `radius` (optional): Potato parcel search radius in meters, default `1000`

### Potato-field GeoTIFF heatmap

```text
GET /api/v1/potato-fields/heatmap.tiff
```

Optional parameters:

- `resolution_deg`, default `0.001`
- `smooth_sigma_pixels`, default `1.5`
- `supersample_factor`, default `2.0`

```powershell
curl.exe "http://localhost:8000/api/v1/potato-fields/heatmap.tiff" `
  -H "X-API-Key: testkey123" `
  --output potato-fields.tiff
```

### GBIF detection-count GeoJSON

```text
GET /api/v1/potato-fields/detection-count-heatmap.geojson
```

Required parameters:

- `start_date`: `YYYY-MM-DD`
- `end_date`: `YYYY-MM-DD`

### Regional emergence-prediction GeoJSON

```text
GET /api/v1/potato-fields/emergence-prediction-heatmap.geojson
```

Required parameter:

- `year`: Prediction year

### Regional first-detection GeoJSON

```text
GET /api/v1/potato-fields/first-detection-heatmap.geojson
```

Required parameter:

- `year`

Optional parameters:

- `start_date`: `YYYY-MM-DD`
- `end_date`: `YYYY-MM-DD`
- `life_stage`: For example `larva` or `adult`

### Detection time-series graph

```text
GET /api/v1/potato-fields/detection-timeseries.png
```

Required parameters:

- `start_date`: `YYYY-MM-DD`
- `end_date`: `YYYY-MM-DD`

Optional parameters:

- `aggregate_days`, default `1`
- `life_stage`
- `use_regions`, default `true`
- `split_life_stages`, default `false`

### Emergence-conditions time-series graph

```text
GET /api/v1/potato-fields/emergence-conditions-timeseries.png
```

Required parameters:

- `latitude`
- `longitude`

## License

See [LICENSE](LICENSE).