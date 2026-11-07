export type AppStatus = { up: boolean; ms: number | null; code: number | null; history: (number | null)[] };
export type App = {
  id: string; name: string; group: string; title: string; desc: string;
  href: string; ping: string | null; icon: string; status: AppStatus | null;
};
export type Group = { id: string; name: string; color: string };
export type AppsTopic = { ok: boolean; at: number; checked: number; up: number; groups: Group[]; apps: App[] };

type Hourly = { time: string[]; temperature_2m: number[]; precipitation_probability: number[]; weather_code: number[] };
type Daily = {
  time: string[]; weather_code: number[]; temperature_2m_max: number[]; temperature_2m_min: number[];
  sunrise: string[]; sunset: string[]; uv_index_max: number[]; precipitation_probability_max: number[];
};
export type City = { name: string; tz: string; current: { temperature_2m: number; weather_code: number }; daily: Daily };
export type MeTopic = {
  ok: boolean; at: number;
  home: {
    name: string; lat: number; lon: number; tz: string;
    current: { temperature_2m: number; apparent_temperature: number; relative_humidity_2m: number; weather_code: number;
      wind_speed_10m: number; is_day: number; precipitation: number };
    hourly: Hourly; daily: Daily;
  };
  aqi: { us_aqi: number; pm2_5: number } | null;
  cities: City[];
};
