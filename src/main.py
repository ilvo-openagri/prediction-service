"""Main module to initialize the Prediction API and run the application."""

# Standard library imports
import logging
import os

# Third-party imports
from dotenv import load_dotenv
import uvicorn

# Local imports
from engines.parcels import ParcelFinderEngine
from engines.coloradobeetle import ColoradoBeetleEngine
from localapi.httpapi import HttpApi
from structures.emergence import HistoricEmergence, Emergence


class PredictionApi(HttpApi):
    """Prediction API for agricultural pest emergence dates and related data."""

    def __init__(
        self,
        title: str,
        welcome_message: str,
        api_keys: dict,
        coloradobeetle_engine: ColoradoBeetleEngine,
        parcel_finder_engine: ParcelFinderEngine,
    ):
        """Initialize the PredictionApi with configuration parameters.
        Args:
            title (str): Title of the API.
            welcome_message (str): Welcome message for the root endpoint.
            api_keys (dict): Mapping of API keys to user names for authentication.
        """
        super().__init__(title, welcome_message, api_keys)
        self._logger = logging.getLogger(__name__)
        self._logger.setLevel(logging.INFO)

        self._coloradobeetle_engine = coloradobeetle_engine
        self._parcel_finder_engine = parcel_finder_engine

        self._endpoints = [
            {
                "function": self._get_historic_emergence,
                "method": "GET",
                "path": "/api/v1/{species}/emergence/historic",
                "response_model": HistoricEmergence,
            },
            {
                "function": self._get_future_emergence,
                "method": "GET",
                "path": "/api/v1/{species}/emergence/",
                "response_model": Emergence,
            },
        ]

    def start(self):
        """Start the API server and register endpoints."""
        super().start()
        # Start the FastAPI server
        uvicorn.run(self.app, host="0.0.0.0", port=8000)

    def register_endpoints(self):
        """Register all application-specific endpoints."""
        for endpoint in self._endpoints:
            if endpoint["method"] == "POST":
                self.register_post_endpoint(
                    endpoint["path"],
                    endpoint["function"],
                    response_model=endpoint["response_model"],
                )
            elif endpoint["method"] == "GET":
                self.register_get_endpoint(
                    endpoint["path"],
                    endpoint["function"],
                    response_model=endpoint["response_model"],
                )
            elif endpoint["method"] == "DELETE":
                self.register_delete_endpoint(
                    endpoint["path"],
                    endpoint["function"],
                    response_model=endpoint["response_model"],
                )
            elif endpoint["method"] == "PUT":
                self.register_put_endpoint(
                    endpoint["path"],
                    endpoint["function"],
                )

    def _get_historic_emergence(
        self, latitude: float, longitude: float, year: int, radius: int = 1000
    ) -> HistoricEmergence:
        """Handler for the GET /api/v1/{species}/emergence/historic endpoint.
        Returns:
            HistoricEmergence: A data model containing the emergence date and surrounding parcels.
        """
        # Find surrounding parcels with potatoes:
        parcel_index = self._parcel_finder_engine.find_nearest_parcel(
            latitude, longitude
        )
        surrounding_parcels = self._parcel_finder_engine.get_surrounding_parcels(
            parcel_index, {"GEWASGROEP": "Aardappelen"}, radius=radius
        )

        # Find the emergence date of the Colorado Beetle for the given location:
        emergence_date = self._coloradobeetle_engine.calculate_historic_emergence(
            self._parcel_finder_engine.get_parcel_geometry_by_index(parcel_index),
            year=year,
        )
        return HistoricEmergence(
            emergence_date=emergence_date, surrounding_parcels=surrounding_parcels
        )

    def _get_future_emergence(
        self, latitude: float, longitude: float, radius: int = 1000
    ) -> Emergence:
        """Handler for the GET /api/v1/{species}/emergence endpoint.
        Returns:
            Emergence: A data model containing the emergence date and surrounding parcels.
        """
        # Find surrounding parcels with potatoes:
        parcel_index = self._parcel_finder_engine.find_nearest_parcel(
            latitude, longitude
        )
        surrounding_parcels = self._parcel_finder_engine.get_surrounding_parcels(
            parcel_index, {"GEWASGROEP": "Aardappelen"}, radius=radius
        )

        # Find the emergence date of the Colorado Beetle for the given location:
        emergence_date = self._coloradobeetle_engine.calculate_future_emergence(
            self._parcel_finder_engine.get_parcel_geometry_by_index(parcel_index)
        )
        return Emergence(
            emergence_date=emergence_date, surrounding_parcels=surrounding_parcels
        )


def main(
    service_account_json: str,
    service_account_email: str,
    parcels_file: str,
):
    """Main function to authenticate and initialize Earth Engine.
    Args:
        service_account_json (str): Path to the service account JSON key file.
        service_account_email (str): Email of the service account.
        parcels_file (str): Path to the parcels shapefile.
    """
    # Initialise the Colorado Beetle Engine with Earth Engine credentials
    colorado_beetle_engine = ColoradoBeetleEngine(
        gee_service_account_email=service_account_email,
        gee_service_account_json=service_account_json,
    )
    colorado_beetle_engine.connect()

    # Load parcel engine:
    parcel_finder = ParcelFinderEngine(parcels_file)

    # Create API:
    prediction_api = PredictionApi(
        title="OpenAgri Prediction API",
        welcome_message="Welcome to the OpenAgri Prediction API!",
        api_keys={"testkey123": "Test User"},
        coloradobeetle_engine=colorado_beetle_engine,
        parcel_finder_engine=parcel_finder,
    )
    prediction_api.register_endpoints()
    prediction_api.start()


if __name__ == "__main__":
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    gee_serviceaccount_json = os.getenv("GOOGLE_EARTH_ENGINE_CREDENTIALS_JSON")
    gee_serviceaccount_email = os.getenv("GOOGLE_EARTH_ENGINE_CREDENTIALS_EMAIL")
    parcels_file_2024 = os.getenv("PARCELS_FILE", "parcels_2024.shp")
    if not gee_serviceaccount_json or not gee_serviceaccount_email:
        raise ValueError(
            (
                "Missing Google Earth Engine credentials.",
                "Please set the following environment variables:",
                "GOOGLE_EARTH_ENGINE_CREDENTIALS_JSON and GOOGLE_EARTH_ENGINE_CREDENTIALS_EMAIL.",
            )
        )
    main(gee_serviceaccount_json, gee_serviceaccount_email, parcels_file_2024)
