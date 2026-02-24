# PredictionService


## Installation

### Requirements
A requirements.txt has been created to install the required dependencies.
To install it:
```bash
python -m pip install -r requirements.txt
```

### Get a service account token
Navigate to https://console.cloud.google.com/iam-admin/serviceaccounts
<ol>
  <li>Select your project</li>
  <li>Press the "Create service account" button</li>
  <li>Fill in a good name for the account</li>
  <li>On the permissions page, give it the "Earth Engine Resource Writer" role</li>
  <li>Complete the creation</li>
  <li>Take note of the registered Email, you will need it later on </li>
</ol>

Generate a key:
<ol>
  <li>On your service account, press "actions" -> "Manage keys"</li>
  <li>Create a key by pressing "Add key" -> "Create new key"</li>
  <li>Select "JSON" and create the key</li>
  <li>A JSON credentials file should now automatically be downloaded</li>
  <li>Store this key securily on your machine or server</li>
</ol>

Create a .env file in the main directory of this repository. You'll need to pass the location of the JSON file, as well as the Email of the service account.
Contents:
```
GOOGLE_EARTH_ENGINE_CREDENTIALS_JSON=<SERVICE_ACCOUNT_JSON>
GOOGLE_EARTH_ENGINE_CREDENTIALS_EMAIL=<SERVICE_ACCOUNT_EMAIL>
```