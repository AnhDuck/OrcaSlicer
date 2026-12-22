#ifndef slic3r_AvoidCrossingPerimeters_hpp_
#define slic3r_AvoidCrossingPerimeters_hpp_

#include "../ExPolygon.hpp"
#include "../EdgeGrid.hpp"
#include "../ConnectedBodies.hpp"
#include "libslic3r/Polyline.hpp"
#include "libslic3r/Polygon.hpp"
#include "libslic3r/BoundingBox.hpp"
#include <memory>
#include <vector>
#include "libslic3r/MultiMaterialSegmentation.hpp"

namespace Slic3r {

// Forward declarations.
class GCode;
class Layer;
class Point;

class AvoidCrossingPerimeters
{
public:
    // Routing around the objects vs. inside a single object.
    void        use_external_mp(bool use = true) { m_use_external_mp = use; };
    bool        used_external_mp() { return m_use_external_mp; }
    void        use_external_mp_once()  { m_use_external_mp_once = true; }
    bool        used_external_mp_once() { return m_use_external_mp_once; }
    void        disable_once()          { m_disabled_once = true; }
    bool        disabled_once() const   { return m_disabled_once; }
    void        reset_once_modifiers()  { m_use_external_mp_once = false; m_disabled_once = false; }

    // What planning travels on a layer needs of its outlines. It depends on nothing but the sliced layers, so it can be
    // computed ahead of the generator, on any thread.
    struct LayerOutlines {
        const Layer             *layer { nullptr };
        // Lslices offseted by half an external perimeter width. Used for detection if line or polyline is inside of any polygon.
        ExPolygons               lslices_offset;
        std::vector<BoundingBox> lslices_offset_bboxes;
        // Tells whether an outline of lslices_offset holds a point. Only for the thread that plans the travels.
        std::unique_ptr<IslandLocator> lslices_offset_locator { std::make_unique<IslandLocator>(lslices_offset, 0, false) };
        // Used for detection of line or polyline is inside of any polygon. It points into lslices_offset.
        EdgeGrid::Grid           grid_lslice;
        // The boundaries that travels inside and outside the object follow.
        Polygons                 internal;
        Polygons                 external;

        LayerOutlines() = default;
        explicit LayerOutlines(const Layer &layer);
        LayerOutlines(const LayerOutlines &) = delete;
        LayerOutlines &operator=(const LayerOutlines &) = delete;
    };
    using LayerOutlinesPtr = std::shared_ptr<const LayerOutlines>;

    // The outlines of the layers about to be printed. Those of any other layer are computed when they are needed.
    void        set_precomputed_layers(std::vector<LayerOutlinesPtr> &&layers) { m_precomputed_layers = std::move(layers); }

    void        init_layer(const Layer &layer);

    Polyline    travel_to(const GCode& gcodegen, const Point& point)
    {
        bool could_be_wipe_disabled;
        return this->travel_to(gcodegen, point, &could_be_wipe_disabled);
    }

    Polyline    travel_to(const GCode& gcodegen, const Point& point, bool* could_be_wipe_disabled);

    struct Boundary {
        // Collection of boundaries used for detection of crossing perimeters for travels
        Polygons                        boundaries;
        // Bounding box of boundaries
        BoundingBoxf                    bbox;
        // Precomputed distances of all points in boundaries
        std::vector<std::vector<float>> boundaries_params;
        // Used for detection of intersection between line and any polygon from boundaries
        EdgeGrid::Grid                  grid;

        void clear()
        {
            boundaries.clear();
            boundaries_params.clear();
        }
    };

private:
    bool           m_use_external_mp { false };
    // just for the next travel move
    bool           m_use_external_mp_once { false };
    // this flag disables reduce_crossing_wall just for the next travel move
    // we enable it by default for the first travel move in print
    bool           m_disabled_once { true };

    LayerOutlinesPtr outlines_of(const Layer &layer) const;

    std::vector<LayerOutlinesPtr> m_precomputed_layers;
    // Of the layer that init_layer() was last called for.
    LayerOutlinesPtr m_outlines { std::make_shared<const LayerOutlines>() };
    // Store all needed data for travels inside object
    Boundary m_internal;
    // Store all needed data for travels outside object
    Boundary m_external;
};

} // namespace Slic3r

#endif // slic3r_AvoidCrossingPerimeters_hpp_
