package models

type AccountRequest struct {
	Testnet bool   `json:"testnet"`
	Address string `json:"address"`
	Mainnet *bool  `json:"mainnet,omitempty"`
	Vault   string `json:"vault"`
	Force   bool   `json:"force"`
}
