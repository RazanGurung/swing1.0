package http

import (
	"errors"
	"net/http"

	"hyperliquid-go/internal/research"

	"github.com/gin-gonic/gin"
)

// ResearchHandler serves the read-only Research Lab API. It holds only the
// research service: it has no access to order, account, signing or exchange
// services by construction.
type ResearchHandler struct {
	svc *research.Service
}

func NewResearchHandler(svc *research.Service) *ResearchHandler {
	return &ResearchHandler{svc: svc}
}

func (h *ResearchHandler) service() *research.Service {
	if h == nil || h.svc == nil {
		return research.NewService(research.Config{})
	}
	return h.svc
}

func noStore(c *gin.Context) { c.Header("Cache-Control", "no-store") }

func writeQueryError(c *gin.Context, err error) {
	var bq *research.BadQueryError
	if errors.As(err, &bq) {
		c.JSON(http.StatusBadRequest, gin.H{"error": bq.Msg})
		return
	}
	var nf *research.NotFoundError
	if errors.As(err, &nf) {
		c.JSON(http.StatusNotFound, gin.H{"error": nf.Msg})
		return
	}
	c.JSON(http.StatusInternalServerError, gin.H{"error": "research query failed"})
}

func (h *ResearchHandler) Status(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().Status())
}

func (h *ResearchHandler) Activity(c *gin.Context) {
	noStore(c)
	out, err := h.service().Activity(c.Request.URL.Query())
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) list(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().List(name, c.Request.URL.Query())
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) Hypotheses() gin.HandlerFunc       { return h.list("hypotheses") }
func (h *ResearchHandler) Experiments() gin.HandlerFunc      { return h.list("experiments") }
func (h *ResearchHandler) Findings() gin.HandlerFunc         { return h.list("findings") }
func (h *ResearchHandler) ModelEvaluations() gin.HandlerFunc { return h.list("model_evaluations") }

func (h *ResearchHandler) Performance(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().Performance())
}

func (h *ResearchHandler) PaperTrading(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().PaperTrading())
}

func (h *ResearchHandler) DataSources(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().DataSources())
}

func (h *ResearchHandler) Resources(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().Resources())
}

// ---- Analytical model registry (read-only) ----

func (h *ResearchHandler) AnalyticalModels(c *gin.Context) {
	noStore(c)
	out, err := h.service().AnalyticalModels(c.Request.URL.Query())
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) RegistrySummary(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().RegistrySummary())
}

func (h *ResearchHandler) AnalyticalModel(c *gin.Context) {
	noStore(c)
	out, err := h.service().AnalyticalModel(c.Param("id"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) ModelSection(section string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().ModelSection(c.Param("id"), section, c.Request.URL.Query())
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) ModelMistakes(c *gin.Context) {
	noStore(c)
	out, err := h.service().ModelMistakes(c.Param("id"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) ModelPredictions(c *gin.Context) {
	noStore(c)
	out, err := h.service().ModelPredictions(c.Param("id"), c.Request.URL.Query())
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) MLEngine(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().MLEngine())
}

func (h *ResearchHandler) ModelValidation(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().ModelValidation())
}

func (h *ResearchHandler) ModelImprovement(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().ModelImprovement())
}

func (h *ResearchHandler) Section(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().PaperSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) Ops(c *gin.Context) {
	noStore(c)
	c.JSON(http.StatusOK, h.service().Ops())
}

func (h *ResearchHandler) RehabilitationSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().RehabilitationSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) RehabilitationList(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().RehabilitationList(name, c.Request.URL.Query())
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) RehabilitationModel(c *gin.Context) {
	noStore(c)
	out, err := h.service().RehabilitationModel(c.Param("id"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) WeightingSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().WeightingSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) WeightingList(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().WeightingList(name, c.Request.URL.Query())
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) WeightingHistory(c *gin.Context) {
	noStore(c)
	out, err := h.service().WeightingHistory(c.Param("asset"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) ExecutionSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().ExecutionSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) RegimeSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().RegimeSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) ExecutionTrade(c *gin.Context) {
	noStore(c)
	out, err := h.service().ExecutionTrade(c.Param("key"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) RiskSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().RiskSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) FusionSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().FusionSection(name, c.Request.URL.Query())
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) FusionDecision(c *gin.Context) {
	noStore(c)
	out, err := h.service().FusionDecision(c.Param("key"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) FusionTrade(c *gin.Context) {
	noStore(c)
	out, err := h.service().FusionTrade(c.Param("key"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) ReplaySection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().ReplaySection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) LeverageSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().LeverageSection(name, c.Request.URL.Query())
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) LeverageOpportunity(c *gin.Context) {
	noStore(c)
	out, err := h.service().LeverageOpportunity(c.Param("key"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) LeverageReplay(c *gin.Context) {
	noStore(c)
	out, err := h.service().LeverageReplay(c.Param("key"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

func (h *ResearchHandler) DecisionEvaluationSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().DecisionEvaluationSection(name, c.Request.URL.Query())
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

func (h *ResearchHandler) DecisionEvaluationDetail(c *gin.Context) {
	noStore(c)
	out, err := h.service().DecisionEvaluationDetail(c.Param("key"))
	if err != nil {
		writeQueryError(c, err)
		return
	}
	c.JSON(http.StatusOK, out)
}

// PromotionSection serves one allowlisted snapshot of the promotion controller. Read-only: there is no handler that issues, edits or overrides a promotion.
func (h *ResearchHandler) PromotionSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().PromotionSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

// EconomicsSection serves one allowlisted snapshot of the economics engine. Read-only: there is no handler that edits a policy, changes a mode or overrides the engine.
func (h *ResearchHandler) EconomicsSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().EconomicsSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

// ReleaseSection serves the installed-release receipt. Read-only: the receipt is written by the deployment tooling, never through this API.
func (h *ResearchHandler) ReleaseSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().ReleaseSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}

// CampaignSection serves one allowlisted snapshot of the historical-campaign exporter. Read-only: there is no handler that starts, pauses or alters the campaign.
func (h *ResearchHandler) CampaignSection(name string) gin.HandlerFunc {
	return func(c *gin.Context) {
		noStore(c)
		out, err := h.service().CampaignSection(name)
		if err != nil {
			writeQueryError(c, err)
			return
		}
		c.JSON(http.StatusOK, out)
	}
}
