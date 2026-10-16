/* Facilities map on project pages (architecture.md section 7.3).
 *
 * rewi-facility-map (on an empty container element)
 *   Draws the project's facilities as points with a popup each. The points
 *   are warehouse's public locations (core.v_facility_public), never exact
 *   confidential sites. Uses ckanext-spatial's Leaflet build and base-map
 *   configuration through ckan.commonLeafletMap, so the map looks like the
 *   dataset extent maps and uses the same tile provider settings.
 *
 * Options (data-module-*):
 *   geojson     FeatureCollection of Point features
 *               (properties: code, name, technology, state)
 *   map_config  ckanext-spatial's h.get_common_map_config()
 */
this.ckan.module('rewi-facility-map', function ($) {
  'use strict';

  function popup(props) {
    var box = $('<div>');
    $('<strong>').text(props.name || props.code).appendTo(box);
    var detail = [props.code, props.technology, props.state]
      .filter(function (part) { return part; }).join(' · ');
    if (detail) { $('<div>').text(detail).appendTo(box); }
    return box[0];
  }

  return {
    options: {
      geojson: null,
      map_config: null
    },

    initialize: function () {
      if (typeof L === 'undefined' || !ckan.commonLeafletMap) {
        this.el.hide();
        return;
      }
      var data = this.options.geojson;
      if (typeof data === 'string') { data = JSON.parse(data); }
      if (!data || !data.features || !data.features.length) {
        this.el.hide();
        return;
      }
      var map = ckan.commonLeafletMap(this.el[0], this.options.map_config,
                                      {attributionControl: true});
      var layer = L.geoJSON(data, {
        pointToLayer: function (feature, latlng) {
          return L.circleMarker(latlng, {
            radius: 7, weight: 2, color: '#33394c', fillColor: '#dd7527',
            fillOpacity: 0.9
          });
        },
        onEachFeature: function (feature, marker) {
          marker.bindPopup(popup(feature.properties || {}));
        }
      }).addTo(map);
      map.fitBounds(layer.getBounds(), {padding: [24, 24], maxZoom: 8});
    }
  };
});
