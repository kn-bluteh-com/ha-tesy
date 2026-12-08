# TESY Convector for Home Assistant

Custom integration for TESY Wi-Fi convectors. **Control is local** (no cloud, no account). The **TESY cloud is optional** and only adds what the heater does not report locally: the room temperature.

> **Unofficial.** This project is not affiliated with or endorsed by TESY. The local protocol and the cloud access were worked out by observing the heaters and the official app, so TESY may change them at any time.

## Features

- Find heaters on your local network or add them by IP address.
- One `climate` entity per heater: on/off and target temperature (10 to 30 °C), fully local.
- Optional TESY cloud account: `current_temperature` comes from the heater's own sensor and `hvac_action` shows whether it is heating.
- Without the cloud the room temperature is simply unavailable (N/A) and control keeps working.
- English and Bulgarian.

## Install

### HACS (custom repository)

1. HACS, then the three dots, then **Custom repositories**.
2. Add `https://github.com/kn-bluteh-com/ha-tesy` with type **Integration**.
3. Install **TESY Convector** and restart Home Assistant.

### Manually

Copy `custom_components/tesy` into your Home Assistant `config/custom_components/` folder and restart.

## Set up

1. **Settings, Devices & services, Add integration, TESY Convector.**
2. Choose **Search the local network** or **Enter an IP address**. Repeat for each heater.
3. Optional: add the integration once more and choose **Add the TESY cloud account** (same e-mail and password as the TESY app). Your password is not stored, only the token the official app also keeps, in Home Assistant's storage.

Heaters are matched with the cloud by their MAC address. If Home Assistant cannot read it (for example it runs in another network segment), the heater still works locally but has no room temperature.

## How it works

Local: `POST /getStatus`, `/onOff`, `/setTemp` on port 80, JSON, no authentication. The local answer does not contain the room temperature.
Cloud: the heater publishes its measured temperature (`currentTemp`) to the TESY MQTT broker. The integration signs in like the app, subscribes to the topics of your heaters and asks for the status once a minute. A value older than 15 minutes is shown as unavailable.

## Known limits

- Presets, schedules and other heater settings are not exposed yet.
- Needs Home Assistant with the `network` component and `paho-mqtt` 2.x (both bundled with current releases).

## Bulgarian / Български

Интеграция за Wi-Fi конвектори TESY. Управлението е **локално**, а облакът на TESY е **по желание** и дава само температурата на стаята. Инсталирай през HACS (персонализирано хранилище) или копирай `custom_components/tesy` в `config/custom_components/`. Добави печките от **Настройки, Устройства и услуги**. Проектът е неофициален.

## License

MIT
