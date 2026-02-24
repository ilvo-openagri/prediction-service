# Standard library imports
import logging
import os

# Third-party imports
from dotenv import load_dotenv

# Local imports
from engines.parcels import ParcelFinderEngine
from engines.coloradobeetle import ColoradoBeetleEngine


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
    lat, lon = 50.98273104727029, 3.7779445907315528
    # Initialise the Colorado Beetle Engine with Earth Engine credentials
    colorado_beetle_engine = ColoradoBeetleEngine(
        gee_service_account_email=service_account_email,
        gee_service_account_json=service_account_json,
    )
    colorado_beetle_engine.connect()

    # Load parcel engine:
    parcel_finder = ParcelFinderEngine(parcels_file)

    # Find surrounding parcels with potatoes:
    parcel_index = parcel_finder.find_nearest_parcel(lat, lon)
    parcel_finder.get_surrounding_parcels(
        parcel_index, {"GEWASGROEP": "Aardappelen"}, radius=1000
    )

    # Find the emergence date of the Colorado Beetle for the given location:
    emergence_date = colorado_beetle_engine.calculate_historic_emergence(
        parcel_finder.get_parcel_by_index(parcel_index), year=2025
    )
    print("Emergence date:", emergence_date)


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
